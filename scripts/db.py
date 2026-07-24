#!/usr/bin/env python3
"""
Shared storage layer for github-star-tools.

Handles configuration (~/.github-star-tools/config.json), the SQLite database
(repos.db), URL normalization/deduplication, and upsert helpers. Uses only the
Python standard library so it runs unchanged inside Claude Code, Codex, and
WorkBuddy sandboxes that have Python 3.
"""

import os
import re
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DATA_DIR = os.path.expanduser("~/.github-star-tools")
CONFIG_FILENAME = "config.json"
DB_FILENAME = "repos.db"

SCHEMA_VERSION = "3"


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #
def data_dir(config=None):
    """Resolve the data directory, honoring config then env override."""
    d = (config or {}).get("data_dir")
    if not d:
        d = os.environ.get("GITHUB_STARS_HOME") or DEFAULT_DATA_DIR
    return os.path.expanduser(d)


def config_path(d=None):
    return os.path.join(data_dir({"data_dir": d} if d else None), CONFIG_FILENAME)


def load_config(d=None):
    p = config_path(d)
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "data_dir": data_dir(),
        "github_token": None,
        "default_top": 7,
        "taxonomy": None,
    }


def save_config(cfg, d=None):
    p = config_path(d)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def db_path(cfg=None):
    return os.path.join(data_dir(cfg), DB_FILENAME)


def get_token(cfg=None):
    return (cfg or load_config()).get("github_token")


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
def get_db(cfg=None):
    cfg = cfg or load_config()
    path = db_path(cfg)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    init_schema(conn)
    return conn


def init_schema(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS repos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT UNIQUE NOT NULL,
            url TEXT,
            name TEXT,
            owner TEXT,
            description TEXT,
            topics TEXT,
            category TEXT,
            subcategory TEXT,
            summary TEXT,
            stars INTEGER,
            language TEXT,
            created_at TEXT,
            pushed_at TEXT,
            imported_at TEXT,
            source TEXT,
            tags TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT
        )
        """
    )
    # Junction table: a repo may belong to MULTIPLE (category, subcategory) pairs.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS repo_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repo_id INTEGER NOT NULL,
            category TEXT NOT NULL,
            subcategory TEXT,
            UNIQUE(repo_id, category, subcategory)
        )
        """
    )
    # Migrate: add subcategory column if an older (v1) DB is present.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(repos)").fetchall()}
    if "subcategory" not in cols:
        conn.execute("ALTER TABLE repos ADD COLUMN subcategory TEXT")
    cur = conn.execute("SELECT value FROM meta WHERE key='schema_version'")
    if not cur.fetchone():
        conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        conn.execute("INSERT INTO meta (key, value) VALUES ('db_created_at', ?)", (_now_iso(),))
    else:
        conn.execute("UPDATE meta SET value=? WHERE key='schema_version'", (SCHEMA_VERSION,))
    # Migrate: backfill the junction table from each repo's legacy primary
    # category/subcategory so existing collections keep their classifications.
    if not conn.execute("SELECT 1 FROM repo_categories LIMIT 1").fetchone():
        for r in conn.execute("SELECT id, category, subcategory FROM repos"):
            if r[1]:
                conn.execute(
                    "INSERT OR IGNORE INTO repo_categories(repo_id, category, subcategory) VALUES(?,?,?)",
                    (r[0], r[1], r[2] or ""),
                )
    conn.commit()


# --------------------------------------------------------------------------- #
# URL normalization / deduplication
# --------------------------------------------------------------------------- #
def normalize_url(url):
    """Normalize a GitHub URL to {'full_name': 'owner/repo', 'url': canonical}.

    Handles http(s), case, trailing slash, trailing .git, and sub-paths such as
    /tree/... /blob/... /issues/... by keeping only the first two path segments.
    Returns None when the input is not a recognizable github.com repo URL.
    """
    if not url:
        return None
    u = url.strip().lower()
    u = re.sub(r"^https?://", "", u)
    m = re.match(r"^(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)", u)
    if not m:
        return None
    owner = m.group(1)
    repo = re.sub(r"\.git$", "", m.group(2)).strip("/")
    if not owner or not repo:
        return None
    full = f"{owner}/{repo}"
    return {"full_name": full, "url": f"https://github.com/{full}"}


# --------------------------------------------------------------------------- #
# Row helpers
# --------------------------------------------------------------------------- #
_COLUMNS = [
    "full_name", "url", "name", "owner", "description", "topics",
    "category", "subcategory", "summary", "stars", "language", "created_at",
    "pushed_at", "imported_at", "source", "tags",
]


def upsert_repo(conn, row, categories=None):
    cols = [c for c in _COLUMNS if c in row and row.get(c) is not None]
    if "full_name" not in cols:
        raise ValueError("row must contain full_name")
    placeholders = ",".join("?" for _ in cols)
    update_cols = [c for c in cols if c != "full_name"]
    update_clause = ",".join(f"{c}=excluded.{c}" for c in update_cols)
    sql = (
        f"INSERT INTO repos ({','.join(cols)}) VALUES ({placeholders}) "
        f"ON CONFLICT(full_name) DO UPDATE SET {update_clause}"
    )
    vals = [row.get(c) for c in cols]
    conn.execute(sql, vals)
    conn.commit()
    # Sync the many-to-many category set, if provided.
    if categories is not None:
        rid = get_repo_id(conn, row.get("full_name"))
        if rid is not None:
            set_repo_categories(conn, rid, categories)


def repo_exists(conn, full_name):
    cur = conn.execute("SELECT 1 FROM repos WHERE full_name=?", (full_name,))
    return cur.fetchone() is not None


def all_full_names(conn):
    return set(r[0] for r in conn.execute("SELECT full_name FROM repos").fetchall())


def get_repo(conn, full_name):
    cur = conn.execute("SELECT * FROM repos WHERE full_name=?", (full_name,))
    row = cur.fetchone()
    if not row:
        return None
    cols = [d[0] for d in cur.description]
    return dict(zip(cols, row))


def update_repo_fields(conn, full_name, category=None, subcategory=None, summary=None, tags=None):
    sets, vals = [], []
    if category is not None:
        sets.append("category=?"); vals.append(category)
    if subcategory is not None:
        sets.append("subcategory=?"); vals.append(subcategory)
    if summary is not None:
        sets.append("summary=?"); vals.append(summary)
    if tags is not None:
        if isinstance(tags, list):
            tags = json.dumps(tags, ensure_ascii=False)
        sets.append("tags=?"); vals.append(tags)
    if not sets:
        return False
    vals.append(full_name)
    conn.execute(f"UPDATE repos SET {','.join(sets)} WHERE full_name=?", vals)
    conn.commit()
    return True


def iter_repos(conn):
    cur = conn.execute("SELECT * FROM repos ORDER BY stars DESC")
    cols = [d[0] for d in cur.description]
    for row in cur.fetchall():
        yield dict(zip(cols, row))


# --------------------------------------------------------------------------- #
# Category (many-to-many) helpers
# --------------------------------------------------------------------------- #
def get_repo_id(conn, full_name):
    cur = conn.execute("SELECT id FROM repos WHERE full_name=?", (full_name,))
    r = cur.fetchone()
    return r[0] if r else None


def set_repo_categories(conn, repo_id, pairs):
    """Replace ALL category pairs for a repo with the given list of
    (category, subcategory) tuples. Empty/blank categories are skipped."""
    conn.execute("DELETE FROM repo_categories WHERE repo_id=?", (repo_id,))
    for cat, sub in pairs:
        if not cat:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO repo_categories(repo_id, category, subcategory) VALUES(?,?,?)",
            (repo_id, cat, sub or ""),
        )
    conn.commit()


def get_repo_categories(conn, repo_id):
    rows = conn.execute(
        "SELECT category, subcategory FROM repo_categories WHERE repo_id=? ORDER BY id",
        (repo_id,),
    ).fetchall()
    return [{"category": r[0], "subcategory": r[1] or ""} for r in rows]


def all_repo_categories(conn):
    """Map full_name -> list of {category, subcategory} for every repo."""
    d = {}
    for fn, cat, sub in conn.execute(
        "SELECT r.full_name, rc.category, rc.subcategory "
        "FROM repos r JOIN repo_categories rc ON rc.repo_id=r.id"
    ):
        d.setdefault(fn, []).append({"category": cat, "subcategory": sub or ""})
    return d


def repo_full_names_with_category(conn, category, subcategory=None):
    """Set of full_name that have the given category (optionally a specific
    subcategory). Used for 'contains' filtering in search."""
    if subcategory:
        rows = conn.execute(
            "SELECT r.full_name FROM repos r "
            "JOIN repo_categories rc ON rc.repo_id=r.id "
            "WHERE rc.category=? AND rc.subcategory=?",
            (category, subcategory),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT r.full_name FROM repos r "
            "JOIN repo_categories rc ON rc.repo_id=r.id "
            "WHERE rc.category=?",
            (category,),
        ).fetchall()
    return {r[0] for r in rows}


if __name__ == "__main__":
    import sys
    # quick self-test
    for sample in [
        "https://github.com/Octocat/Hello-World",
        "http://github.com/foo/bar.git",
        "https://github.com/owner/repo/tree/main/src",
        "not a url",
    ]:
        print(sample, "->", normalize_url(sample))

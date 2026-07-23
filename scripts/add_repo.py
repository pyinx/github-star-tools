#!/usr/bin/env python3
"""
Capability 3 — Add a single GitHub repository by URL.

Normalizes the URL, fetches metadata via the GitHub REST API, auto-classifies
the repository by function, and stores it in the local collection. The agent
may pass --category / --summary / --tags to override the defaults (this is how
it writes the Chinese intro or refines the classification).
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db
import github_api
import classify


def main():
    ap = argparse.ArgumentParser(description="Add a single GitHub repo by URL")
    ap.add_argument("--url", required=True, help="GitHub repository URL")
    ap.add_argument("--category", help="Override auto-classified 一级分类")
    ap.add_argument("--subcategory", help="Override auto-classified 二级分类")
    ap.add_argument("--summary", help="Chinese intro/summary for the repo")
    ap.add_argument("--tags", help="Comma-separated extra tags")
    ap.add_argument("--data-dir", help="Override data directory")
    args = ap.parse_args()

    norm = db.normalize_url(args.url)
    if not norm:
        print(f"[add] not a valid GitHub URL: {args.url}")
        sys.exit(1)

    cfg = db.load_config(args.data_dir)
    conn = db.get_db(cfg)

    if db.repo_exists(conn, norm["full_name"]):
        print(f"[add] already in collection: {norm['full_name']} "
              f"(use update_repo.py to modify)")
        conn.close()
        sys.exit(0)

    try:
        meta = github_api.fetch_repo(norm["full_name"], db.get_token(cfg))
    except github_api.GithubError as e:
        print(f"[add] fetch failed: {e}")
        conn.close()
        sys.exit(1)

    # GitHub may have renamed/transferred the repo; always store the API-canonical
    # full_name so deduplication is consistent across add/import/trending.
    full_name = meta["full_name"]
    if full_name != norm["full_name"] and db.repo_exists(conn, full_name):
        print(f"[add] already in collection (as {full_name}): {norm['full_name']}")
        conn.close()
        sys.exit(0)

    text = " ".join([
        meta["name"] or "",
        meta["description"] or "",
        " ".join(meta["topics"] or []),
        meta.get("language") or "",
    ])
    auto_cat, auto_sub = classify.classify(text, cfg)
    category = args.category or auto_cat
    subcategory = args.subcategory or auto_sub

    row = {
        "full_name": full_name,
        "url": meta["url"] or norm["url"],
        "name": meta["name"],
        "owner": meta["owner"],
        "description": meta["description"],
        "topics": json.dumps(meta["topics"] or [], ensure_ascii=False),
        "category": category,
        "subcategory": subcategory,
        "summary": args.summary or meta["description"],
        "stars": meta["stars"],
        "language": meta["language"],
        "created_at": meta["created_at"],
        "pushed_at": meta["pushed_at"],
        "imported_at": datetime.now(timezone.utc).isoformat(),
        "source": "add",
        "tags": json.dumps(
            [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else [],
            ensure_ascii=False,
        ),
    }
    db.upsert_repo(conn, row)
    conn.close()
    sub_disp = f" / {subcategory}" if subcategory else ""
    print(f"[add] added {norm['full_name']} -> category={category}{sub_disp}, stars={meta['stars']}")


if __name__ == "__main__":
    main()

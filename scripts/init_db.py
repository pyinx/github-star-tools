#!/usr/bin/env python3
"""
Capability 1 — Initialize the local collection store.

Creates the data directory (default ~/.github-star-tools) containing config.json
and repos.db (SQLite). This is the MANDATORY first step before any other
capability. The operation is idempotent: if config.json already exists it is
kept unless --force is supplied.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db


def main():
    ap = argparse.ArgumentParser(description="Initialize github-star-tools local store")
    ap.add_argument("--data-dir", help="Override data directory (default ~/.github-star-tools)")
    ap.add_argument("--token", help="Optional GitHub token (raises rate limits, enables remote search/hybrid)")
    ap.add_argument("--top", type=int, default=7, help="Default number of recommendations (5-10)")
    ap.add_argument("--force", action="store_true", help="Rebuild config.json even if it already exists")
    args = ap.parse_args()

    d = args.data_dir or db.DEFAULT_DATA_DIR
    data_dir = db.data_dir({"data_dir": d})
    os.makedirs(data_dir, exist_ok=True)

    cfg_path = db.config_path(d)
    if os.path.exists(cfg_path) and not args.force:
        print(f"[init] config already exists at {cfg_path} — keeping it. Use --force to rebuild.")
    else:
        cfg = {
            "data_dir": data_dir,
            "github_token": args.token,
            "default_top": args.top,
            "taxonomy": None,
        }
        db.save_config(cfg, d)
        print(f"[init] wrote config -> {cfg_path}")

    cfg = db.load_config(d)
    conn = db.get_db(cfg)
    cur = conn.execute("SELECT COUNT(*) FROM repos")
    count = cur.fetchone()[0]
    conn.close()

    print(f"[init] database ready at {db.db_path(cfg)}")
    print(f"[init] done. repositories currently in collection: {count}")


if __name__ == "__main__":
    main()

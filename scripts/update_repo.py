#!/usr/bin/env python3
"""
Helper — Refine a stored repository's category, summary, or tags.

Used by the agent to correct the auto-classification or to write the Chinese
intro (summary) after fetching more context (README / description) online.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db


def main():
    ap = argparse.ArgumentParser(description="Update a stored repo's fields")
    ap.add_argument("--url", required=True, help="GitHub repository URL")
    ap.add_argument("--category", help="New 一级分类")
    ap.add_argument("--subcategory", help="New 二级分类")
    ap.add_argument("--summary", help="New Chinese intro/summary")
    ap.add_argument("--tags", help="Comma-separated tags (replaces existing)")
    ap.add_argument("--data-dir", help="Override data directory")
    args = ap.parse_args()

    norm = db.normalize_url(args.url)
    if not norm:
        print(f"[update] not a valid GitHub URL: {args.url}")
        sys.exit(1)

    cfg = db.load_config(args.data_dir)
    conn = db.get_db(cfg)

    if not db.repo_exists(conn, norm["full_name"]):
        print(f"[update] not found in collection: {norm['full_name']}")
        conn.close()
        sys.exit(1)

    tags = None
    if args.tags is not None:
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]

    ok = db.update_repo_fields(
        conn, norm["full_name"],
        category=args.category, subcategory=args.subcategory,
        summary=args.summary, tags=tags,
    )
    conn.close()

    if ok:
        print(f"[update] updated {norm['full_name']}")
    else:
        print("[update] nothing to update (provide --category/--summary/--tags)")


if __name__ == "__main__":
    main()

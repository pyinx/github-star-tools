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
import github_api
import classify


def _resolve_full_name(norm, cfg, conn):
    """Return the full_name to operate on, resolving a renamed/transferred repo
    to its API-canonical name when the normalized name isn't in the collection."""
    if db.repo_exists(conn, norm["full_name"]):
        return norm["full_name"]
    # Try the canonical name from the API (e.g. facebook/react -> react/react).
    try:
        meta = github_api.fetch_repo(norm["full_name"], db.get_token(cfg))
        canon = meta["full_name"]
        if canon != norm["full_name"] and db.repo_exists(conn, canon):
            return canon
    except github_api.GithubError:
        pass
    return None


def main():
    ap = argparse.ArgumentParser(description="Update a stored repo's fields")
    ap.add_argument("--url", required=True, help="GitHub repository URL")
    ap.add_argument("--category", help="一级分类（逗号分隔可多个，如 '视频,AI'）；覆盖/追加分类")
    ap.add_argument("--subcategory", help="二级分类（逗号分隔，与 --category 按位置配对）")
    ap.add_argument("--append", action="store_true",
                    help="将 --category/--subcategory 追加到现有分类，而非替换")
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

    target = _resolve_full_name(norm, cfg, conn)
    if not target:
        print(f"[update] not found in collection: {norm['full_name']}")
        conn.close()
        sys.exit(1)

    rid = db.get_repo_id(conn, target)
    existing = db.get_repo_categories(conn, rid) if rid is not None else []
    existing_pairs = [(e["category"], e["subcategory"]) for e in existing]

    # Category handling: replace (default) or append (--append).
    if args.category:
        forced = classify.parse_category_pairs(args.category, args.subcategory)
        if args.append:
            seen = set(existing_pairs)
            pairs = list(existing_pairs)
            for p in forced:
                if p not in seen:
                    pairs.append(p)
                    seen.add(p)
        else:
            pairs = forced
        db.set_repo_categories(conn, rid, pairs)
        # Keep the primary (display) category/subcategory in sync with the first.
        db.update_repo_fields(conn, target,
                              category=pairs[0][0], subcategory=pairs[0][1])
        cats_disp = " / ".join(f"{c}{('/' + s) if s else ''}" for c, s in pairs)
        print(f"[update] 分类已更新 -> [{cats_disp}]")
    else:
        print(f"[update] 现有分类: " + " / ".join(
            f"{c}{('/' + s) if s else ''}" for c, s in existing_pairs) or "（无）")

    tags = None
    if args.tags is not None:
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]

    ok = db.update_repo_fields(
        conn, target,
        summary=args.summary, tags=tags,
    )
    conn.close()

    if ok:
        print(f"[update] updated {target}")
    elif not args.category:
        print("[update] nothing to update (provide --category/--summary/--tags)")


if __name__ == "__main__":
    main()

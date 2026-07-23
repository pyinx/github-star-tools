#!/usr/bin/env python3
"""
Capability 4 — Recommend GitHub repositories from the Trending page.

Scrapes https://github.com/trending (no official API exists), filters out repos
already in the local collection, and returns 5-10 candidates ranked by stars.
When scraping fails (network sandbox or markup change), pass URLs fetched by
the agent via WebFetch using --urls, and this script will fetch each repo's
metadata itself.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db
import github_api
import classify


def parse_urls(text):
    out = []
    # Split first so a comma/newline-joined list is treated as separate URLs
    # (the regex below would otherwise greedily consume the separators).
    for part in re.split(r"[,\s]+", text or ""):
        part = part.strip().rstrip(".,;")
        if not part:
            continue
        n = db.normalize_url(part)
        if n:
            out.append(n["full_name"])
    return out


def classify_rec(rec, cfg=None):
    """Best-effort two-level classification from whatever metadata is available."""
    topics = rec.get("topics") or []
    if isinstance(topics, str):
        try:
            topics = json.loads(topics)
        except Exception:
            topics = []
    text = " ".join([
        rec.get("description") or "",
        rec.get("language") or "",
        " ".join(topics) if isinstance(topics, list) else "",
    ])
    cat, sub = classify.classify(text, cfg)
    return cat, sub


def build_report(recs, since, language, data_dir):
    lines = [
        "# GitHub Trending 推荐",
        "",
        f"- 周期: {since}" + (f" / 语言: {language}" if language else ""),
        f"- 时间: {datetime.now(timezone.utc).isoformat()}",
        f"- 推荐数量: {len(recs)}（已过滤本地已收藏）",
        "",
        "| # | 仓库 | 一级分类 | 二级分类 | Stars | 语言 | 简介 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, r in enumerate(recs, 1):
        summary = (r.get("description") or "").replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {i} | [{r['full_name']}]({r.get('url')}) | {r.get('cat') or ''} | "
            f"{r.get('sub') or ''} | {r.get('stars', 0)} | {r.get('language') or ''} | {summary} |"
        )
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Recommend trending GitHub repos not yet collected")
    ap.add_argument("--language", help="Trending language filter (e.g. python, rust)")
    ap.add_argument("--since", default="daily", choices=["daily", "weekly", "monthly"])
    ap.add_argument("--top", type=int, help="Number of recommendations (5-10)")
    ap.add_argument("--urls", help="Fallback: comma-separated trending URLs (agent WebFetch)")
    ap.add_argument("--export", help="Write Markdown report to this path")
    ap.add_argument("--data-dir")
    args = ap.parse_args()

    cfg = db.load_config(args.data_dir)
    conn = db.get_db(cfg)
    known = db.all_full_names(conn)

    top = args.top or cfg.get("default_top", 7)
    top = max(5, min(10, top))

    candidates = []
    if args.urls:
        names = parse_urls(args.urls)
        token = db.get_token(cfg)
        for fn in names:
            try:
                candidates.append(github_api.fetch_repo(fn, token))
            except github_api.GithubError:
                candidates.append({
                    "full_name": fn,
                    "url": f"https://github.com/{fn}",
                    "description": "",
                    "stars": 0,
                    "language": None,
                })
    else:
        try:
            candidates = github_api.fetch_trending(args.language, args.since)
        except github_api.GithubError as e:
            trending_url = "https://github.com/trending" + (
                f"/{args.language}" if args.language else "") + f"?since={args.since}"
            print(f"[recommend] {e}")
            print(f"[recommend] fallback: WebFetch {trending_url}, then re-run with --urls <url1,url2,...>")
            conn.close()
            sys.exit(1)

    recs = [c for c in candidates if c["full_name"] not in known]
    recs.sort(key=lambda x: -(x.get("stars") or 0))
    recs = recs[:top]
    # attach best-effort classification for display
    for r in recs:
        r["cat"], r["sub"] = classify_rec(r, cfg)
    conn.close()

    print(f"# GitHub Trending 推荐（{args.since}"
          + (f" / {args.language}" if args.language else "") + f"）：{len(recs)} 条未收藏")
    for i, r in enumerate(recs, 1):
        sub_disp = f" / {r['sub']}" if r.get("sub") else ""
        print(f"  {i}. {r['full_name']}  [{r['cat']}{sub_disp}]  "
              f"★{r.get('stars', 0)}  {r.get('language') or ''}  "
              f"{(r.get('description') or '')[:60]}")
    print("\n[recommend] 收藏选中的仓库：add_repo.py --url <url> 或 import_repos.py --urls <...>")

    if recs:
        if args.export:
            out_path = args.export
        else:
            reports_dir = os.path.join(db.data_dir(cfg), "reports")
            os.makedirs(reports_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            out_path = os.path.join(reports_dir, f"trending-{ts}.md")
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(build_report(recs, args.since, args.language, db.data_dir(cfg)))
        print(f"[recommend] report -> {out_path}")


if __name__ == "__main__":
    main()

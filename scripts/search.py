#!/usr/bin/env python3
"""
Capability 5 — Search the local GitHub collection (and optionally GitHub remote).

Local mode: tokenize the query (Latin words + individual CJK characters), score
each stored repo by weighted overlap across name/topics/category/description/
summary/tags, and rank by relevance. Substring matching is used so a query token
that appears anywhere in a field counts (good recall without a Chinese segmenter).

Hybrid mode (--hybrid): additionally query the GitHub search API, merge results,
tag each as [LOCAL] / [REMOTE] / [已收藏] (already in collection), de-duplicate by
full_name, and present local matches first (by relevance) then remote (by stars).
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

WEIGHTS = {
    "name": 3.0,
    "topics": 2.0,
    "category": 2.0,
    "description": 1.5,
    "summary": 1.0,
    "tags": 1.0,
}


def tokenize(text):
    if not text:
        return []
    t = text.lower()
    toks = re.findall(r"[a-z0-9_]+", t)
    toks += re.findall(r"[\u4e00-\u9fff]", t)
    return toks


def _json_list(v):
    if not v:
        return ""
    if isinstance(v, list):
        return " ".join(v)
    try:
        lst = json.loads(v)
        return " ".join(lst) if isinstance(lst, list) else str(v)
    except Exception:
        return str(v)


def score_repo(repo, qtokens, category_keywords):
    score = 0.0
    cat = repo.get("category") or ""
    sub = repo.get("subcategory") or ""
    cat_text = (cat + " " + sub + " " + category_keywords.get(cat, "")).lower()
    fields = {
        "name": (repo.get("name") or "").lower(),
        "topics": _json_list(repo.get("topics")).lower(),
        "category": cat_text,
        "description": (repo.get("description") or "").lower(),
        "summary": (repo.get("summary") or "").lower(),
        "tags": _json_list(repo.get("tags")).lower(),
    }
    for f, w in WEIGHTS.items():
        ft = fields[f]
        for q in qtokens:
            if q and q in ft:
                score += w
    return score


def cat_disp(repo):
    cat = repo.get("category") or ""
    sub = repo.get("subcategory") or ""
    return f"{cat} / {sub}" if sub else cat


def build_report(query, local, remote, known, data_dir):
    lines = [
        f"# GitHub 搜索报告：{query}",
        "",
        f"- 时间: {datetime.now(timezone.utc).isoformat()}",
        f"- 本地匹配: {len(local)} 条；远程: {len(remote)} 条",
        "",
        "## 本地匹配（按相关度）",
        "",
        "| 相关度 | 仓库 | 一级分类 | 二级分类 | Stars | 简介 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for s, repo in local:
        summary = (repo.get("summary") or repo.get("description") or "").replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {s:.1f} | [{repo['full_name']}]({repo.get('url')}) | "
            f"{repo.get('category') or ''} | {repo.get('subcategory') or ''} | "
            f"{repo.get('stars', 0)} | {summary} |"
        )
    if remote:
        lines += ["", "## 远程结果（GitHub 搜索，按 stars）", "",
                  "| 状态 | 仓库 | Stars | 简介 |", "| --- | --- | --- | --- |"]
        for r in remote:
            tag = "已收藏" if r["full_name"] in known else "REMOTE"
            summary = (r.get("description") or "").replace("|", "/").replace("\n", " ")
            lines.append(
                f"| {tag} | [{r['full_name']}]({r.get('url')}) | {r.get('stars', 0)} | {summary} |"
            )
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Search the local GitHub collection")
    ap.add_argument("query", help="Search keywords or a natural-language need")
    ap.add_argument("--limit", type=int, default=10, help="Max results to show")
    ap.add_argument("--hybrid", action="store_true", help="Also search GitHub remotely and merge")
    ap.add_argument("--category", help="Restrict local results to a 一级分类")
    ap.add_argument("--subcategory", help="Restrict local results to a 二级分类")
    ap.add_argument("--token", help="GitHub token for remote search")
    ap.add_argument("--export", help="Write Markdown report to this path")
    ap.add_argument("--data-dir")
    args = ap.parse_args()

    cfg = db.load_config(args.data_dir)
    conn = db.get_db(cfg)
    cat_kw = classify.category_keyword_map(cfg)

    qtokens = tokenize(args.query)

    local = []
    for repo in db.iter_repos(conn):
        if args.category and repo.get("category") != args.category:
            continue
        if args.subcategory and repo.get("subcategory") != args.subcategory:
            continue
        s = score_repo(repo, qtokens, cat_kw) if qtokens else 0.0
        local.append((s, repo))
    if not qtokens:
        # empty query → rank purely by stars
        local.sort(key=lambda x: -(x[1].get("stars") or 0))
    else:
        local = [(s, r) for s, r in local if s > 0]
        local.sort(key=lambda x: (-x[0], -(x[1].get("stars") or 0)))

    remote = []
    if args.hybrid:
        token = args.token or db.get_token(cfg)
        try:
            remote = github_api.search_repos(args.query, token, max(args.limit * 2, 20))
        except github_api.GithubError as e:
            print(f"[search] remote search failed: {e} (showing local only)")

    known = db.all_full_names(conn)
    conn.close()

    print(f"# 本地匹配（相关度排序）：{len(local)} 条")
    for s, repo in local[: args.limit]:
        print(f"  [{s:.1f}] {repo['full_name']}  ({cat_disp(repo)}) "
              f"★{repo.get('stars', 0)}  {(repo.get('summary') or repo.get('description') or '')[:80]}")

    if args.hybrid:
        print(f"\n# 远程推荐（GitHub 搜索，按 stars）：{len(remote)} 条")
        shown = 0
        for r in remote:
            if shown >= args.limit:
                break
            tag = "[已收藏]" if r["full_name"] in known else "[REMOTE]"
            print(f"  {tag} {r['full_name']}  ★{r.get('stars', 0)}  {(r.get('description') or '')[:80]}")
            shown += 1

    if local or remote:
        if args.export:
            out_path = args.export
        else:
            reports_dir = os.path.join(db.data_dir(cfg), "reports")
            os.makedirs(reports_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            out_path = os.path.join(reports_dir, f"search-{ts}.md")
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(build_report(args.query, local, remote, known, db.data_dir(cfg)))
        print(f"\n[search] report -> {out_path}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Capability 2 — Import GitHub repositories from a file or URL list.

Accepts:
  --file PATH        a .md or .txt file; GitHub URLs are extracted via regex
  --urls u1,u2,...    a comma-separated URL list
  --urls-file PATH    a file with one URL per line
  --category C        force a single 一级分类 for every imported repo
  --subcategory S     force a single 二级分类 for every imported repo
  --export PATH       write a Markdown report (default: <data_dir>/reports/...)
  --overwrite         re-fetch and update repos already in the collection

For PDF input: pure-stdlib PDF parsing is unreliable, so the agent should read
the PDF itself (it has native PDF support), extract the GitHub URLs, and pass
them via --urls or --urls-file.

Each repo is normalized, de-duplicated against the local collection, fetched via
the GitHub API, auto-classified by function, and stored (source='import'). The
default summary is the API description; the agent may enrich it with a Chinese
intro via update_repo.py.
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db
import github_api
import classify

URL_RE = re.compile(r"https?://[^\s)\]]*github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", re.I)


def extract_urls(text):
    out = []
    for m in URL_RE.finditer(text or ""):
        u = m.group(0).rstrip(".,;")
        if db.normalize_url(u):
            out.append(u)
    return out


def _dedupe(urls):
    seen, ordered = set(), []
    for u in urls:
        n = db.normalize_url(u)
        if not n:
            continue
        if n["full_name"] not in seen:
            seen.add(n["full_name"])
            ordered.append(u)
    return ordered


def build_report(rows, data_dir):
    lines = [
        "# GitHub 收藏导入报告",
        "",
        f"- 导入时间: {datetime.now(timezone.utc).isoformat()}",
        f"- 数据目录: {data_dir}",
        f"- 本次导入: {len(rows)}",
        "",
        "| 仓库 | 一级分类 | 二级分类 | Stars | 语言 | 简介 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        # Each repo may carry several (category, subcategory) pairs via _cats.
        cats = r.get("_cats") or [(r.get("category"), r.get("subcategory"))]
        cat_col = " / ".join(c for c, s in cats if c)
        sub_col = " / ".join(s for c, s in cats if s)
        summary = (r.get("summary") or "").replace("|", "/").replace("\n", " ")
        lines.append(
            f"| [{r['full_name']}]({r['url']}) | {cat_col} | {sub_col} | "
            f"{r.get('stars', 0)} | {r.get('language') or ''} | {summary} |"
        )
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="Import GitHub repos from a file or URL list")
    ap.add_argument("--file", help="Path to .md/.txt file")
    ap.add_argument("--urls", help="Comma-separated URLs")
    ap.add_argument("--urls-file", help="File with one URL per line")
    ap.add_argument("--category", help="强制全部归入指定一级分类（逗号分隔可多个，如 '视频,AI'）")
    ap.add_argument("--subcategory", help="强制二级分类（逗号分隔，与 --category 按位置配对）")
    ap.add_argument("--export", help="Write Markdown report to this path")
    ap.add_argument("--overwrite", action="store_true", help="Update existing repos")
    ap.add_argument("--data-dir", help="Override data directory")
    args = ap.parse_args()

    raw = []
    if args.file:
        if not os.path.exists(args.file):
            print(f"[import] file not found: {args.file}")
            sys.exit(1)
        with open(args.file, "r", encoding="utf-8", errors="replace") as f:
            raw = extract_urls(f.read())
    if args.urls:
        raw += [u.strip() for u in args.urls.split(",") if u.strip()]
    if args.urls_file:
        with open(args.urls_file, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line and db.normalize_url(line):
                    raw.append(line)

    urls = _dedupe(raw)
    if not urls:
        print("[import] no GitHub URLs found.")
        sys.exit(0)

    cfg = db.load_config(args.data_dir)
    data_dir = db.data_dir(cfg)
    conn = db.get_db(cfg)
    token = db.get_token(cfg)

    imported, skipped = [], 0
    for u in urls:
        norm = db.normalize_url(u)
        if db.repo_exists(conn, norm["full_name"]) and not args.overwrite:
            skipped += 1
            print(f"[import] skip (exists): {norm['full_name']}")
            continue
        try:
            meta = github_api.fetch_repo(norm["full_name"], token)
        except github_api.GithubError as e:
            print(f"[import] fetch failed {norm['full_name']}: {e}")
            continue

        # Store the API-canonical full_name so renames/transfers dedupe correctly.
        full_name = meta["full_name"]
        if full_name != norm["full_name"] and db.repo_exists(conn, full_name) and not args.overwrite:
            skipped += 1
            print(f"[import] skip (exists as {full_name}): {norm['full_name']}")
            continue

        text = " ".join([
            meta["name"] or "",
            meta["description"] or "",
            " ".join(meta["topics"] or []),
            meta.get("language") or "",
        ])
        # Build the full set of (category, subcategory) pairs. Explicit
        # --category/--subcategory (comma lists) override the auto-classification.
        if args.category:
            pairs = classify.parse_category_pairs(args.category, args.subcategory)
        else:
            pairs = classify.classify_multi(text, cfg, top_n=3)
        category, subcategory = pairs[0]
        row = {
            "full_name": full_name,
            "url": meta["url"] or norm["url"],
            "name": meta["name"],
            "owner": meta["owner"],
            "description": meta["description"],
            "topics": json.dumps(meta["topics"] or [], ensure_ascii=False),
            "category": category,
            "subcategory": subcategory,
            "summary": meta["description"],
            "stars": meta["stars"],
            "language": meta["language"],
            "created_at": meta["created_at"],
            "pushed_at": meta["pushed_at"],
            "imported_at": datetime.now(timezone.utc).isoformat(),
            "source": "import",
            "tags": json.dumps([], ensure_ascii=False),
        }
        row["_cats"] = pairs
        db.upsert_repo(conn, row, categories=pairs)
        imported.append(row)
        cats_disp = " / ".join(f"{c}{('/' + s) if s else ''}" for c, s in pairs)
        print(f"[import] + {norm['full_name']} ({cats_disp})")
        time.sleep(0.4)  # courtesy pause to avoid hammering the API

    conn.close()

    print(f"\n[import] done. imported={len(imported)} skipped(existing)={skipped}")
    if imported:
        if args.export:
            out_path = args.export
        else:
            reports_dir = os.path.join(data_dir, "reports")
            os.makedirs(reports_dir, exist_ok=True)
            ts = datetime.now().strftime("%Y%m%d-%H%M%S")
            out_path = os.path.join(reports_dir, f"import-{ts}.md")
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(build_report(imported, data_dir))
        print(f"[import] report -> {out_path}")


if __name__ == "__main__":
    main()

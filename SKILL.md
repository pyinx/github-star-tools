---
name: github-star-tools
description: 个人 GitHub 仓库收藏管理器。用于初始化本地收藏库、从 Markdown/PDF/TXT 文件批量导入并归类 GitHub 仓库、按链接单独收藏、基于 GitHub Trending 推荐未收藏的仓库、以及按关键词在本地库（或本地加远程混合）中检索排序。触发场景：manage github stars, import github repos, 收藏 GitHub 仓库, GitHub 仓库整理, 推荐 GitHub 趋势项目, 搜索我的 GitHub 收藏。
agent_created: true
license: Complete terms in LICENSE.txt
version: 1.1.0
---

# GitHub Star Tools

Personal GitHub repository collection manager. Runs unchanged inside Claude Code, Codex, and WorkBuddy — every bundled script uses only the Python standard library, so there is no `pip install` step.

## Overview

Collect, categorize, and rediscover the GitHub repositories you care about. All data lives in `~/.github-star-tools/` (a `config.json` + a SQLite `repos.db`) so the same collection is shared across every supported tool on one machine.

## Quick Start

Run the init step **once**, before any other capability:

```
python scripts/init_db.py
```

Optionally pass `--token <github_token>` to raise GitHub API rate limits and to enable remote search / hybrid mode.

## Capabilities

### 1. Initialize — required first step
Run `python scripts/init_db.py [--data-dir DIR] [--token TOKEN] [--top N] [--force]`.
Creates `~/.github-star-tools/` with `config.json` and `repos.db`. Idempotent: an existing `config.json` is kept unless `--force` is given.

### 2. Import from a file
Extract GitHub URLs from a Markdown or TXT file, fetch each repo's metadata, classify it by function (一级 + 二级), and store it.
```
python scripts/import_repos.py --file notes.md [--category C] [--subcategory S] [--export report.md] [--overwrite]
python scripts/import_repos.py --urls "url1,url2" [--urls-file list.txt]
```
- PDF input: the agent reads the PDF itself (it has native PDF support), extracts the GitHub URLs, then passes them via `--urls` or `--urls-file`. Pure-stdlib PDF parsing is intentionally not performed.
- Each repo is auto-classified from its topics/description into **up to 3** (一级+二级) pairs — a repo may legitimately belong to several categories (e.g. an AI video editor → 视频/视频编辑 + AI/图像生成). To force a specific set, pass `--category` / `--subcategory` as **comma-separated lists** (`--category "视频,AI" --subcategory "视频编辑,图像生成"`); they are paired positionally. The stored summary defaults to the API description. To write a proper Chinese intro or refine the categories, use `update_repo.py` (see below).
- A Markdown report is written to `~/.github-star-tools/reports/import-<ts>.md` (override with `--export`), listing **all** 一级分类 / 二级分类 per repo (a repo may span multiple).

### 3. Add a single repository
```
python scripts/add_repo.py --url https://github.com/owner/repo [--category C] [--subcategory S] [--summary "中文简介"] [--tags "a,b"]
```
Auto-classifies into **up to 3** (一级+二级) pairs and stores them all. `--category` / `--subcategory` (comma-separated for multiple) / `--summary` / `--tags` override the defaults. Already-collected repos are skipped (use `update_repo.py` to change them). Renamed/transferred repos are stored under their canonical `full_name`, so deduplication stays consistent.

### 4. Recommend from Trending
```
python scripts/trending_recommend.py [--language LANG] [--since daily|weekly|monthly] [--top N] [--urls u1,u2] [--export report.md]
```
Scrapes `https://github.com/trending`, filters out repos already in the collection, and returns 5–10 candidates ranked by stars. Each candidate is shown with a suggested 一级/二级 分类.
- Network / sandbox note: if scraping fails, use WebFetch on `https://github.com/trending?since=daily` (optionally `/<language>`), then re-run with `--urls "<url1>,<url2>"`.
- Collect chosen ones with `add_repo.py` or `import_repos.py --urls`.

### 5. Search
```
python scripts/search.py "query or need" [--limit N] [--category C] [--subcategory S] [--hybrid] [--token TOKEN] [--export report.md]
```
- Local mode scores every stored repo by weighted token overlap across name / topics / 一级+二级分类 / description / summary / tags, then ranks by relevance. A repo's **all** categories are considered, so matching any of its categories boosts it.
- `--category` / `--subcategory` **restrict to repos that *contain* the given category** (a repo may have several). Combine with `--subcategory` to narrow further.
- `--hybrid` also queries the GitHub search API, merges the results, tags each as `[LOCAL]` / `[REMOTE]` / `[已收藏]`, and de-duplicates by repo.
- A Markdown report is written to `~/.github-star-tools/reports/search-<ts>.md` (override with `--export`).

### Refine a stored repo
```
python scripts/update_repo.py --url <url> [--category C] [--subcategory S] [--append] [--summary "..."] [--tags "a,b"]
```
- Sets the repo's full category set. By default `--category`/`--subcategory` **replace** the existing classifications; add `--append` to **merge** the new pairs into the existing ones instead.
- `--category` / `--subcategory` accept comma-separated lists (paired positionally), so a repo can hold multiple categories.
- `--summary` / `--tags` update the Chinese intro / tags (these replace the previous value).

## Classification / taxonomy (两级, 支持多分类)

Categories live in `references/categories.json` (the single source of truth) as a **两级结构**: a list of 一级分类 (e.g. 视频), each with its own `keywords` and a list of 二级分类 (e.g. 视频创作 / 视频编辑 / 视频搬运 / 视频二创 / 视频转码处理 / 视频播放 / 直播推流 / 字幕配音), each also with `keywords`. The script first routes a repo to its 一级分类, then to the best-matching 二级分类 within it (keyword substring match, case-insensitive, works for English and Chinese). Edit that file freely to add categories or tune keywords — the agent may also set both levels explicitly via `add_repo.py` / `update_repo.py` (`--category` / `--subcategory`).

**A repository can belong to multiple categories.** Internally each repo's classifications are stored as a many-to-many set (see `repo_categories` in `references/schema.md`); the `category` / `subcategory` columns on `repos` keep only the *primary* (first) one for quick display. `classify_multi()` returns the top few matching (一级, 二级) pairs, and every script accepts comma-separated `--category`/`--subcategory` to assign several at once. The auto-classification is a suggestion — refine it any time with `update_repo.py`.

## Notes & limits
- Scripts use only the Python standard library; run them with `python3` from the skill directory.
- The anonymous GitHub API allows 60 requests/hour (search API 10/min); supply a token in config or via `--token` to raise the limits.
- Chinese search uses token + substring matching (no segmenter), so recall is approximate.
- The collection in `~/.github-star-tools/` is personal data and is NOT part of the skill package.

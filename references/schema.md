# Schema & Scoring Reference

## Data location
- `~/.github-star-tools/config.json` — `{ data_dir, github_token, default_top, taxonomy }`
- `~/.github-star-tools/repos.db` — SQLite database
- `~/.github-star-tools/reports/` — Markdown reports from import / search / trending

Override `data_dir` with the `GITHUB_STARS_HOME` environment variable or the
`--data-dir` flag on any script.

## Table: repos
| column | type | notes |
| --- | --- | --- |
| id | INTEGER PK | internal id |
| full_name | TEXT UNIQUE | canonical `owner/repo` (lowercase) |
| url | TEXT | canonical `https://github.com/owner/repo` |
| name | TEXT | repository name |
| owner | TEXT | owner login |
| description | TEXT | API description (English) |
| topics | TEXT | JSON array, e.g. `["llm","cli"]` |
| category | TEXT | 一级分类 — **primary (first) classification only**; a repo may have several, stored in `repo_categories` |
| subcategory | TEXT | 二级分类 paired with the primary `category`; may be empty |
| summary | TEXT | Chinese intro; agent-written via update_repo.py |
| stars | INTEGER | stargazers_count |
| language | TEXT | primary language |
| created_at | TEXT | ISO from API |
| pushed_at | TEXT | ISO from API |
| imported_at | TEXT | ISO when stored locally |
| source | TEXT | import / add / trending / search / manual |
| tags | TEXT | JSON array of user/agent tags |

## Table: repo_categories (many-to-many)
A repository can belong to **multiple** (category, subcategory) pairs. This
table holds the full set; `repos.category` / `repos.subcategory` are only the
primary (first) pair, kept for quick display.

| column | type | notes |
| --- | --- | --- |
| id | INTEGER PK | internal id |
| repo_id | INTEGER | FK → repos.id |
| category | TEXT | 一级分类 |
| subcategory | TEXT | 二级分类 (may be empty) |
| (unique) | — | `(repo_id, category, subcategory)` is unique |

Helpers in `db.py`: `set_repo_categories`, `get_repo_categories`,
`all_repo_categories`, `repo_full_names_with_category`.

## Table: meta
Key/value pairs: `schema_version` (currently `3`, reflects the `repo_categories`
table and multi-category support), `db_created_at`.

## Search relevance scoring (local mode)
For a query, tokenize into Latin words + individual CJK characters. For each
stored repo, count how many query tokens appear (as substrings) in each field,
then sum weighted hits:

| field | weight |
| --- | --- |
| name | 3.0 |
| topics | 2.0 |
| category (ALL of the repo's 一级分类名 + 二级分类名 + 两级所有 keywords) | 2.0 |
| description | 1.5 |
| summary | 1.0 |
| tags | 1.0 |

The category search text combines, for **every** classification a repo has, its
一级分类 name, 二级分类 name, and all keywords from both levels (see
`classify.category_keyword_map`). A repo's full category set is aggregated, so a
query token matching a 二级 classification keyword (e.g. "剪辑") boosts the repo
even when the query never names the top-level category, and repos with multiple
relevant categories get extra coverage.

Results are sorted by score descending, then by stars descending. Substring
matching gives reasonable recall without a Chinese segmenter, but semantic
matching is approximate.

## Hybrid mode
Local results are listed first (by relevance); remote results from the GitHub
search API follow (by stars). Each remote item is tagged `[REMOTE]` or
`[已收藏]` when it is already in the local collection. De-duplication uses the
canonical `full_name`.

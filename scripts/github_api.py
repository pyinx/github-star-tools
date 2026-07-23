#!/usr/bin/env python3
"""
GitHub data access layer (pure standard library, no pip dependencies).

- fetch_repo(full_name, token): single repo metadata via REST API
- search_repos(query, token, limit): GitHub search API (remote mode)
- fetch_trending(language, since): scrape github.com/trending HTML

GitHub has NO official Trending API, so fetch_trending parses HTML. The
selectors are centralized in TRENDING_ARTICLE_RE / helpers so they are easy to
update if GitHub changes markup. When scraping fails (network sandbox or markup
change), callers should fall back to the agent using WebFetch and pass URLs via
--urls.
"""

import json
import re
import time
import urllib.request
import urllib.parse
from urllib.error import URLError, HTTPError

API = "https://api.github.com"
UA = {"User-Agent": "github-star-tools/1.0", "Accept": "application/vnd.github+json"}

# Seconds to wait when rate limit is exhausted (search API is tight anonymously).
_RATE_SLEEP = 2.0


class GithubError(Exception):
    pass


def _http_get_json(url, token=None, timeout=15):
    headers = dict(UA)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            remaining = resp.headers.get("X-RateLimit-Remaining")
            return json.loads(body), remaining
    except HTTPError as e:
        msg = ""
        try:
            msg = json.loads(e.read().decode("utf-8", "replace")).get("message", "")
        except Exception:
            msg = str(e)
        if e.code == 403 and "rate limit" in msg.lower():
            raise GithubError("GitHub API rate limit exceeded. Add a token or wait.")
        raise GithubError(f"HTTP {e.code}: {msg}")
    except URLError as e:
        raise GithubError(f"Network error: {e.reason}")


def _http_get_text(url, timeout=15):
    headers = dict(UA)
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", "replace")
    except HTTPError as e:
        raise GithubError(f"HTTP {e.code} fetching trending page")
    except URLError as e:
        raise GithubError(f"Network error: {e.reason}")


def fetch_repo(full_name, token=None):
    url = f"{API}/repos/{full_name}"
    data, remaining = _http_get_json(url, token)
    owner = (data.get("owner") or {}).get("login")
    return {
        "full_name": (data.get("full_name") or full_name).lower(),
        "url": data.get("html_url"),
        "name": data.get("name"),
        "owner": owner,
        "description": data.get("description") or "",
        "topics": data.get("topics") or [],
        "language": data.get("language"),
        "stars": data.get("stargazers_count") or 0,
        "created_at": data.get("created_at"),
        "pushed_at": data.get("pushed_at"),
    }


def search_repos(query, token=None, limit=10):
    params = {
        "q": query,
        "per_page": str(limit),
        "sort": "stars",
        "order": "desc",
    }
    url = f"{API}/search/repositories?" + urllib.parse.urlencode(params)
    try:
        data, _ = _http_get_json(url, token)
    except GithubError as e:
        # search API rate limit is tight; surface a clear message
        raise GithubError(f"search failed: {e}")
    items = (data or {}).get("items", [])
    return [
        {
            "full_name": (it.get("full_name") or "").lower(),
            "url": it.get("html_url"),
            "description": it.get("description") or "",
            "topics": it.get("topics") or [],
            "language": it.get("language"),
            "stars": it.get("stargazers_count") or 0,
        }
        for it in items
    ]


# --------------------------------------------------------------------------- #
# Trending (HTML scraping)
# --------------------------------------------------------------------------- #
_ARTICLE_SPLIT = re.compile(r'<article[^>]*class="[^"]*Box-row[^"]*"', re.I)
_REPO_HREF = re.compile(r'href="/([^"/]+)/([^"/?#]+)"')
# Description: the GitHub trending description paragraph uses class "col-9 ...".
# Fall back to the first <p> if that class is absent (markup drift).
_DESC_RE = re.compile(r'<p[^>]*class="[^"]*col-9[^"]*"[^>]*>(.*?)</p>', re.S | re.I)
_DESC_RE_FALLBACK = re.compile(r"<p[^>]*>(.*?)</p>", re.S | re.I)
# Stars counter may carry id="repo-stars-counter-star" with title="N", or appear
# as the count inside the /stargazers link. Try both.
_STARS_RE = re.compile(r'id="repo-stars-counter-star"[^>]*title="([\d,]+)"', re.I | re.S)
_STARS_RE2 = re.compile(r'href="[^"]*?/stargazers"[^>]*>\s*([\d,]+)', re.I)
_LANG_RE = re.compile(r'itemprop="programmingLanguage">([^<]+)<', re.I)


def parse_trending(html):
    repos = []
    blocks = _ARTICLE_SPLIT.split(html)
    for block in blocks[1:]:
        m = _REPO_HREF.search(block)
        if not m:
            continue
        owner, repo = m.group(1), m.group(2)
        if not owner or not repo:
            continue
        full = f"{owner}/{repo}".lower()
        dm = _DESC_RE.search(block) or _DESC_RE_FALLBACK.search(block)
        desc = re.sub(r"<[^>]+>", "", dm.group(1)).strip() if dm else ""
        stars = 0
        sm = _STARS_RE.search(block)
        if sm:
            stars = int(sm.group(1).replace(",", ""))
        else:
            sm2 = _STARS_RE2.search(block)
            if sm2:
                try:
                    stars = int(sm2.group(1).replace(",", ""))
                except ValueError:
                    stars = 0
        lang = ""
        lm = _LANG_RE.search(block)
        if lm:
            lang = lm.group(1).strip()
        repos.append({
            "full_name": full,
            "url": f"https://github.com/{full}",
            "description": desc,
            "stars": stars,
            "language": lang,
        })
    return repos


def fetch_trending(language=None, since="daily"):
    url = "https://github.com/trending"
    if language:
        url += "/" + urllib.parse.quote(language)
    url += "?since=" + urllib.parse.quote(since)
    html = _http_get_text(url)
    repos = parse_trending(html)
    if not repos:
        raise GithubError(
            "Trending page returned no repos (markup may have changed or network blocked). "
            "Use --urls with URLs fetched via WebFetch as a fallback."
        )
    return repos


if __name__ == "__main__":
    import sys
    # smoke test on a known repo
    try:
        r = fetch_repo("octocat/hello-world")
        print("fetched:", r["full_name"], r["stars"])
    except GithubError as e:
        print("fetch error:", e)

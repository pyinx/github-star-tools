#!/usr/bin/env python3
"""
Two-level classification helper for github-star-tools.

Reads the editable taxonomy at references/categories.json (a 一级分类 +
二级分类 hierarchy) and maps a repo's name/description/topics/language to a
(category, subcategory) pair using keyword (substring) matching. This is the
deterministic fallback used by the scripts; the agent may refine the pair and
write it back via update_repo.py. The taxonomy is the single source of truth
and is safe for users to edit.
"""

import json
import re
from pathlib import Path

DEFAULT_FALLBACK = "工具"


def taxonomy_path(cfg=None):
    if cfg and cfg.get("taxonomy"):
        return cfg["taxonomy"]
    skill_dir = Path(__file__).resolve().parent.parent
    return str(skill_dir / "references" / "categories.json")


def load_taxonomy(cfg=None):
    p = taxonomy_path(cfg)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"version": 2, "categories": [{
            "name": DEFAULT_FALLBACK,
            "keywords": [],
            "subcategories": [{"name": "其他", "keywords": []}],
        }]}


def _hits(text, keywords):
    """Count how many keywords appear as substrings in text (case-insensitive)."""
    n = 0
    for kw in keywords:
        k = (kw or "").lower().strip()
        if k and k in text:
            n += 1
    return n


def classify(text, cfg=None, fallback=DEFAULT_FALLBACK):
    """Return the single best-matching (category, subcategory) pair.

    Kept for backward compatibility; it returns the top result of
    classify_multi(). See classify_multi() for the scoring details.
    """
    pairs = classify_multi(text, cfg, top_n=1)
    return pairs[0] if pairs else (fallback, "")


def classify_multi(text, cfg=None, top_n=3, fallback=DEFAULT_FALLBACK):
    """Return up to `top_n` (category, subcategory) pairs, best-scoring first.

    A repo may legitimately belong to several categories (e.g. a video editor
    that is also AI-powered). This returns ALL categories with a positive score,
    de-duplicated, sorted by descending combined score, capped at `top_n`.

    Scoring per category: own keyword hits + 0.5 * best matching subcategory
    hits (so a repo that only matches a subcategory keyword, e.g. "剪辑", still
    routes to the right top-level category). Within a category the
    highest-scoring subcategory is chosen.
    """
    tax = load_taxonomy(cfg)
    cats = tax.get("categories", [])
    text = (text or "").lower()

    scored = []
    for c in cats:
        own = _hits(text, c.get("keywords", []))
        sub_name, sub_score = "", 0
        for sub in c.get("subcategories", []):
            s = _hits(text, sub.get("keywords", []))
            if s > sub_score:
                sub_score = s
                sub_name = sub["name"]
        combined = own + 0.5 * sub_score
        if combined > 0:
            scored.append(((c["name"], sub_name if sub_score > 0 else ""), combined))

    scored.sort(key=lambda x: -x[1])
    seen, result = set(), []
    for pair, _ in scored:
        if pair in seen:
            continue
        seen.add(pair)
        result.append(pair)
        if len(result) >= top_n:
            break
    return result or [(fallback, "")]


def parse_category_pairs(category_arg, subcategory_arg):
    """Parse comma-separated --category / --subcategory CLI values into a list
    of (category, subcategory) pairs, matched positionally.

    Examples:
      "视频,AI"                      -> [("视频",""), ("AI","")]
      "视频,AI" / "视频编辑,图像生成" -> [("视频","视频编辑"), ("AI","图像生成")]
    """
    cats = [c.strip() for c in (category_arg or "").split(",") if c.strip()]
    subs = [s.strip() for s in (subcategory_arg or "").split(",") if s.strip()]
    pairs = []
    for i, c in enumerate(cats):
        sub = subs[i] if i < len(subs) else ""
        pairs.append((c, sub))
    return pairs


def category_list(cfg=None):
    """Top-level category names (for the agent to enumerate)."""
    return [c["name"] for c in load_taxonomy(cfg).get("categories", [])]


def taxonomy_tree(cfg=None):
    """Full nested taxonomy (top-level -> subcategories) for the agent."""
    return load_taxonomy(cfg).get("categories", [])


def category_keyword_map(cfg=None):
    """Map category name -> space-joined text of all its keywords AND
    subcategory names/keywords. Used by search scoring so that a query token
    matching a subcategory keyword (e.g. "剪辑") boosts the parent category.
    """
    m = {}
    for c in load_taxonomy(cfg).get("categories", []):
        parts = list(c.get("keywords", []))
        parts.append(c["name"])
        for sub in c.get("subcategories", []):
            parts.append(sub["name"])
            parts += list(sub.get("keywords", []))
        m[c["name"]] = " ".join(parts)
    return m


if __name__ == "__main__":
    import sys
    samples = [
        "A fast video editor built with ffmpeg and rust for cutting clips",
        "An AI video generation tool that turns text into talking avatars",
        "youtube-dl a command-line program to download YouTube videos",
        "Stable Diffusion web UI for generating images from prompts",
        "A rust compiler and language toolchain",
    ]
    for s in samples:
        print(f"  {s}\n    -> {classify(s)}")
    print("categories:", category_list())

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
    """Return the best-matching (category, subcategory) pair for the text.

    text is typically built by the caller as:
        f"{name} {description} {' '.join(topics)} {language}"

    A category's score is the sum of its own keyword hits plus half of the best
    matching subcategory's hits (so a repo that only matches a subcategory
    keyword, e.g. "剪辑", still routes to the right top-level category). The top
    category by combined score wins; within it, the highest-scoring subcategory
    is chosen (empty string when none matches). Ties go to the earlier category.
    """
    tax = load_taxonomy(cfg)
    cats = tax.get("categories", [])
    text = (text or "").lower()

    best_cat, best_sub, best_score = fallback, "", 0.0
    found = False
    for c in cats:
        own = _hits(text, c.get("keywords", []))
        sub_name, sub_score = "", 0
        for sub in c.get("subcategories", []):
            s = _hits(text, sub.get("keywords", []))
            if s > sub_score:
                sub_score = s
                sub_name = sub["name"]
        combined = own + 0.5 * sub_score
        if combined > best_score:
            best_score = combined
            best_cat = c["name"]
            best_sub = sub_name if sub_score > 0 else ""
            found = True
    return (best_cat, best_sub) if found else (fallback, "")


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

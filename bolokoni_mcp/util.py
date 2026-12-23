"""Shared utilities for bolokoni: text normalization, element matching, geometry.

These functions are pure: no desktop access, no permissions, no framework imports.
They can be unit-tested on any platform.
"""
from __future__ import annotations

import unicodedata
from urllib.parse import urlsplit

# Roles that are usually just labels of something else: shown once per distinct name.
WEAK_ROLES = frozenset({"text", "group", "image", "heading", "cell", "row", "tabs",
                        "label", "filler", "panel"})

# Friendly role name -> tuple of substrings looked for in the accessibility role.
ROLE_KINDS = {
    "button": ("push button", "button", "toggle button"),
    "text": ("text", "entry", "password text", "terminal", "document web",
             "editbox", "spin button", "static text"),
    "field": ("text", "entry", "password text", "terminal", "document web",
              "editbox", "spin button", "static text", "text field"),
    "text field": ("text field", "entry"),
    "input": ("text", "entry", "text field"),
    "entry": ("text field", "entry"),
    "menu item": ("menu item", "check menu item", "radio menu item"),
    "row": ("list item", "table row", "tree item", "row", "page tab", "icon",
            "table cell"),
    "checkbox": ("check box",),
    "tab": ("page tab",),
    "link": ("link",),
    "slider": ("slider",),
    "switch": ("switch", "toggle"),
}


def norm(v: str | None) -> str:
    """Fold accents, case and whitespace: 'Save As…' -> 'save as'."""
    v = unicodedata.normalize("NFKD", v or "")
    v = v.replace("\u2019", "'").replace("\u2018", "'")  # l\u2019onglet, as French interfaces write it
    folded = " ".join("".join(c for c in v if not unicodedata.combining(c)).lower().split())
    folded = folded.rstrip(". ")
    return folded or v


def match_elements(items, query: str, role: str = ""):
    """Rank elements by how well their name matches `query`.

    Returns a list of (rank, element) sorted by rank, where rank 0 is an exact
    name match, 1 starts-with, 2 contains.  Empty query matches everything at
    rank 0.  `role` filters by a friendly role name (see ROLE_KINDS).
    """
    q, want = norm(query), norm(role)
    kinds = ROLE_KINDS.get(want)
    out = []
    for e in items:
        if want:
            ok = e.role in kinds if kinds else want in e.role
            if not ok:
                continue
        name = norm(e.name)
        if q:
            if not name:
                continue
            rank = 0 if name == q else (1 if name.startswith(q) else
                                        (2 if q in name else None))
            if rank is None:
                continue
        else:
            rank = 0
        out.append((rank, e))
    out.sort(key=lambda t: t[0])
    return out


def best_rank_only(items, query: str, role: str = ""):
    """Like match_elements but keeps only elements at the best rank.

    Returns (matches, best_rank).  When query is empty, all elements match at
    rank 0.  Elements at rank > 2 are dropped unless they are the best available.
    """
    found = match_elements(items, query, role)
    if not found:
        return [], 0
    best = found[0][0]
    kept = [(r, e) for r, e in found if r == best or r < 3]
    return kept, best


def meet(a, b):
    """Common part of two boxes (x0, y0, x1, y1)."""
    return (max(a[0], b[0]), max(a[1], b[1]),
            min(a[2], b[2]), min(a[3], b[3]))


ALL_BOX = (-10.0 ** 6, -10.0 ** 6, 10.0 ** 6, 10.0 ** 6)


def site(url: str) -> str:
    """Host of a web address, without www."""
    host = (urlsplit(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host

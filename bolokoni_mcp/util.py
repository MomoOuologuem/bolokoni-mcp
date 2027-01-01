"""Shared utilities for bolokoni: text normalization, element matching, geometry.

These functions are pure: no desktop access, no permissions, no framework imports.
They can be unit-tested on any platform.
"""
from __future__ import annotations

import re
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
    # nor accents, nor signs that are not seen: some titles have them in the middle of a word
    folded = " ".join("".join(c for c in v if not unicodedata.combining(c) and unicodedata.category(c) != "Cf").lower().split())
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


def batch_step(step):
    """(tool, arguments) of a step: {"action": tool, ...arguments}, or {"tool": tool, "arguments": {...}}.
    The second is for the tools that have an argument named action, such as window."""
    step = dict(step)
    if "tool" not in step:
        return step.pop("action", None), step
    name, inside = step.pop("tool"), step.pop("arguments", None)
    return name, {**step, **(inside if isinstance(inside, dict) else {})}


# What cannot be taken back, or reaches somebody else: whole words, folded by norm()
_GRAVE = re.compile(r"\b(send|delete|erase|buy|purchase|pay|place (your )?order|publish|post|submit|empty (trash|bin)|uninstall"
                    r"|envoyer|supprimer|effacer|acheter|payer|commander|passer (la )?commande|publier|vider la corbeille|desinstaller)\b")
_NOT = re.compile(r"\b(don't|do not|cancel|undo|ne pas|annuler)\b")


def is_grave(name, role):
    """Does a button say that it sends, pays or deletes? Only a sign: many such buttons have another name, or none."""
    s = norm(name)
    return any(k in role for k in ("button", "menu item", "link")) and len(s) <= 60 and bool(_GRAVE.search(s)) and not _NOT.search(s)


def _over(a, b):
    """Is the middle of one box (x0, y0, x1, y1) inside the other?"""
    inside = lambda p, q: q[0] <= (p[0] + p[2]) / 2 <= q[2] and q[1] <= (p[1] + p[3]) / 2 <= q[3]
    return inside(a, b) or inside(b, a)


def the_one(hits, name, items=(), nth=None, place=lambda e: e.box):
    """The element meant by a name, among hits: those that match it equally well, in reading order.

    What is drawn at the same place, such as a button and the link around it, is one thing. When there are several
    things, nobody guesses: the error lists them, each with something that is only near it, and nth chooses.
    items: all that was read, in the same order. place gives the box (x0, y0, x1, y1) of an element, or None.
    """
    exact = all(norm(e.name) == norm(name) for e in hits)
    things = []  # (element, box)
    for e in [e for e in hits if getattr(e, "enabled", True)] or hits:
        box = place(e)
        if things and (not box or any(not b or _over(box, b) and (exact or e.describe() == t.describe()) for t, b in things)):
            continue  # nothing tells that it is another one
        things.append((e, box))
    things = [e for e, _ in things]
    if nth is not None:
        if isinstance(nth, bool) or not isinstance(nth, (int, float)) or nth != int(nth) or not 1 <= nth <= len(things):
            raise ValueError(f"nth is {nth!r}, but {len(things)} thing{'s' * (len(things) > 1)} can be meant by {name!r}: 1 is the first")
        return things[int(nth) - 1]
    if len(things) == 1:
        return things[0]
    before, last = [[] for _ in things], 0  # names read between the one before and this one
    for e in items:
        if last < len(things) and e is things[last]:
            last += 1
        elif last < len(things) and e.name and norm(e.name) != norm(name):
            before[last].append(e.name)
    lines = []
    for n, e in enumerate(things[:12]):
        others = {norm(x) for m, names in enumerate(before) if m != n for x in names}
        near = next((x for x in reversed(before[n]) if norm(x) not in others), None)
        lines.append(f"{n + 1}. {e.describe()}" + (f', after "{near[:60]}"' if near else ""))
    more = f"; ... {len(things) - 12} more" if len(things) > 12 else ""
    raise ValueError(f"nothing was clicked: several elements match {name!r}. Be more precise, or give nth: " + "; ".join(lines) + more
                     + ". If this does not tell which one, take a screenshot")


def meet(a, b):
    """Common part of two boxes (x0, y0, x1, y1)."""
    return (max(a[0], b[0]), max(a[1], b[1]),
            min(a[2], b[2]), min(a[3], b[3]))


ALL_BOX = (-10.0 ** 6, -10.0 ** 6, 10.0 ** 6, 10.0 ** 6)


def site(url: str) -> str:
    """Host of a web address, without www."""
    host = (urlsplit(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


class ZoomView:
    """The last zoomed image: what is seen in it can be pointed at with its own pixels.

    An application that does not describe its interface (a game, a drawing) is only known by
    its image. In an enlarged one, an error of a few pixels is less than one on the screen."""
    TOOLS = frozenset({"click", "move_mouse", "drag", "scroll"})
    PROP = {"in_zoom": {"type": "boolean", "description": "The coordinates are pixels of the last zoom image"}}
    SIDE, MOST = 1280, 8.0  # of an enlarged image, and how much larger it may be

    def __init__(self):
        self.view = None  # (x0, y0, x1, y1) in pixels of the screenshot, (width, height) of the image

    def shown(self, box, size):
        self.view = tuple(float(v) for v in box), tuple(size)

    def larger(self, w, h):
        """Size to give to a region of w x h pixels."""
        f = min(self.MOST, self.SIDE / max(w, h))
        return max(1, round(w * f)), max(1, round(h * f))

    def plain(self, name, args):
        """The same call, with pixels of the screenshot."""
        if name not in self.TOOLS or str(args.get("in_zoom", "")).strip().lower() not in ("true", "1", "yes"):
            return args
        if not self.view:
            raise ValueError("in_zoom needs a zoom first")
        (x0, y0, x1, y1), (w, h) = self.view
        out = {k: v for k, v in args.items() if k != "in_zoom"}
        for key in ("x", "from_x", "to_x", "y", "from_y", "to_y"):
            if out.get(key) is not None:
                v, (low, high, size) = float(out[key]), (x0, x1, w) if key.endswith("x") else (y0, y1, h)
                if not 0 <= v <= size:
                    raise ValueError(f"{key}={v:g} is outside the zoom image, which is {w}x{h}")
                out[key] = low + v * (high - low) / size
        return out

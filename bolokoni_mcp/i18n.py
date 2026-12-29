"""What people read on the screen, in English, French, Bamanankan and N'Ko.

Bamanankan is written in its official Latin spelling. The N'Ko texts are the same
Bamanankan sentences in the N'Ko script, produced by to_nko(), without tone marks.
Answers to the assistant stay in English: it translates them for the user.
"""
from __future__ import annotations

import os
import re
import sys

LANGUAGES = {"en": "English", "fr": "French", "bm": "Bamanankan (Bambara), in its Latin spelling",
             "nqo": "N'Ko: Manding written in the N'Ko script"}

# key: (alone, with a name)
TEXTS = {
    "en": {
        "look": ("looking",), "zoom": ("looking closely",), "read": ("reading the window",),
        "type": ("typing",), "keys": ("pressing keys",), "click": ("clicking", "clicking {}"),
        "point": ("pointing",), "drag": ("dragging",), "scroll": ("scrolling",), "open": ("opening", "opening {}"),
        "page": ("opening a page",), "wait": ("waiting", "waiting for {}"), "many": ("several actions",),
        "command": ("running a command",), "close": ("closing", "closing {}"), "window": ("arranging a window", "arranging {}"),
        "behind": ("working in the background",), "work": ("working",), "live": ("live",), "agent": ("{} agent",), "agents": ("{} agents",),
        "act": ("{} action",), "acts": ("{} actions",), "using": ("Bolokɔni is using your computer",),
        "listen": ("listening",), "asking": ("Allow the microphone in the window of macOS",),
        "listening": ("Speak now, Bolokɔni is listening",), "heard": ("Heard", "Heard: “{}”"),
        "esc": ("stop", "{} to stop"), "stopped": ("Bolokɔni has stopped",), "soon": ("In a moment", "Bolokɔni is about to click “{}”")},
    "fr": {
        "look": ("regarde",), "zoom": ("regarde de près",), "read": ("lit la fenêtre",),
        "type": ("écrit",), "keys": ("appuie sur des touches",), "click": ("clique", "clique sur {}"),
        "point": ("pointe",), "drag": ("fait glisser",), "scroll": ("fait défiler",), "open": ("ouvre", "ouvre {}"),
        "page": ("ouvre une page",), "wait": ("attend", "attend {}"), "many": ("plusieurs actions",),
        "command": ("exécute une commande",), "close": ("ferme", "ferme {}"), "window": ("place une fenêtre", "place {}"),
        "behind": ("travaille en arrière-plan",), "work": ("travaille",), "live": ("en direct",), "agent": ("{} agent",), "agents": ("{} agents",),
        "act": ("{} action",), "acts": ("{} actions",), "using": ("Bolokɔni utilise votre ordinateur",),
        "listen": ("écoute",), "asking": ("Autorisez le micro dans la fenêtre de macOS",),
        "listening": ("Parlez, Bolokɔni vous écoute",), "heard": ("Entendu", "Entendu : « {} »"),
        "esc": ("arrêter", "{} pour arrêter"), "stopped": ("Bolokɔni est arrêté",), "soon": ("Dans un instant", "Bolokɔni va cliquer sur « {} »")},
    "bm": {
        "look": ("bɛ ka filɛli kɛ",), "zoom": ("bɛ ka filɛli kɛ ka ɲɛ",), "read": ("bɛ ka finɛtiri kalan",),
        "type": ("bɛ ka sɛbɛnni kɛ",), "keys": ("bɛ ka butɔn digi",), "click": ("bɛ ka digili kɛ", "bɛ ka {} digi"),
        "point": ("bɛ ka yɔrɔ jira",), "drag": ("bɛ ka fɛn sama",), "scroll": ("bɛ ka ɲɛ lamaga",),
        "open": ("bɛ ka dayɛlɛli kɛ", "bɛ ka {} dayɛlɛ"), "page": ("bɛ ka siti dayɛlɛ",),
        "wait": ("bɛ ka makɔnɔni kɛ", "bɛ ka {} makɔnɔ"), "many": ("bɛ ka baara caman kɛ",),
        "command": ("bɛ ka cikan dɔ waleya",), "close": ("bɛ ka datuguli kɛ", "bɛ ka {} datugu"),
        "window": ("bɛ ka finɛtiri labɛn", "bɛ ka {} labɛn"), "behind": ("bɛ ka baara kɛ kɔfɛ",),
        "work": ("bɛ ka baara kɛ",), "live": ("baara la",),
        "agent": ("baarakɛla {}",), "agents": ("baarakɛla {}",), "act": ("wale {}",), "acts": ("wale {}",),
        "using": ("Bolokɔni bɛ ka baara kɛ ni i ka ɔridinatɛri ye",),
        "listen": ("bɛ ka lamɛnni kɛ",), "asking": ("Sira di mikoro ma finɛtiri kɔnɔ",),
        "listening": ("Kuma sisan, Bolokɔni bɛ ka i lamɛn",), "heard": ("A y'a mɛn", "A y'a mɛn: « {} »"),
        "esc": ("a jɔ", "{} digi walasa ka a jɔ"), "stopped": ("Bolokɔni jɔra",), "soon": ("bɛ ka digili kɛ", "Bolokɔni bɛna {} digi")},
}

_VOWELS = dict(zip("aeiɛuoɔ", "ߊߋߌߍߎߏߐ"))
_CONSONANTS = {"gb": "ߜ", "b": "ߓ", "p": "ߔ", "t": "ߕ", "j": "ߖ", "c": "ߗ", "d": "ߘ", "r": "ߙ", "s": "ߛ", "g": "ߜ߭",
               "f": "ߝ", "k": "ߞ", "l": "ߟ", "m": "ߡ", "ɲ": "ߢ", "n": "ߣ", "h": "ߤ", "w": "ߥ", "y": "ߦ", "z": "ߖ߭", "ŋ": "ߒ"}
_NASAL = "\u07f2"
_SIGNS = {",": "\u07f8", "!": "\u07f9", "'": "\u07f4", "\u2019": "\u07f4"}


def to_nko(s):
    """Bamanankan in the N'Ko script, from its Latin spelling. Leaves {} and the signs it does not have as they are."""
    out, i, s = [], 0, s.lower()
    while i < len(s):
        ch, nxt = s[i], s[i + 1:i + 2]
        if ch in _VOWELS:
            out.append(_VOWELS[ch])
        elif ch == "n" and i and s[i - 1] in _VOWELS and nxt not in _VOWELS:
            out.append(_NASAL)  # n closing a syllable: a nasal vowel
        elif s[i:i + 2] in _CONSONANTS:
            out.append(_CONSONANTS[s[i:i + 2]])
            i += 1
        else:
            out.append(_CONSONANTS.get(ch) or _SIGNS.get(ch, ch))
        i += 1
    return "".join(out)


TEXTS["nqo"] = {k: tuple(map(to_nko, v)) for k, v in TEXTS["bm"].items()}


def pick(tag):
    """The language of TEXTS for a tag such as fr-ML, bm_ML.UTF-8 or bm-Nkoo, or None."""
    tag = str(tag or "").strip().lower().replace("_", "-").replace("'", "")
    parts = re.split(r"[-.@]", tag)
    if parts[0] in ("nqo", "nko") or "nkoo" in parts:
        return "nqo"
    if parts[0] in ("bm", "bam", "bambara", "bamanankan"):
        return "bm"
    if parts[0] in ("fr", "fra", "fre", "french", "francais", "français"):
        return "fr"
    return "en" if parts[0] in ("en", "eng", "english") else None


def _mac_languages():
    """Preferred languages of the user, in order."""
    try:
        import ctypes
        from ctypes import c_bool, c_long, c_uint32, c_void_p
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFLocaleCopyPreferredLanguages.restype = cf.CFArrayGetValueAtIndex.restype = c_void_p
        cf.CFArrayGetCount.restype, cf.CFArrayGetCount.argtypes = c_long, [c_void_p]
        cf.CFArrayGetValueAtIndex.argtypes = [c_void_p, c_long]
        cf.CFStringGetCString.restype = c_bool
        cf.CFStringGetCString.argtypes = [c_void_p, ctypes.c_char_p, c_long, c_uint32]
        cf.CFRelease.argtypes = [c_void_p]
        langs, out, buf = cf.CFLocaleCopyPreferredLanguages(), [], ctypes.create_string_buffer(64)
        for i in range(cf.CFArrayGetCount(langs)):
            if cf.CFStringGetCString(cf.CFArrayGetValueAtIndex(langs, i), buf, 64, 0x08000100):
                out.append(buf.value.decode())
        cf.CFRelease(langs)
        return out
    except (OSError, AttributeError):
        return []


def _windows_languages():
    """The same in the settings of Windows, then the language of its menus."""
    import ctypes
    import locale
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\International\User Profile") as key:
            out = list(winreg.QueryValueEx(key, "Languages")[0])
    except OSError:
        out = []
    return out + [locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage())]


def chosen():
    """Language set by the user in BOLOKONI_LANG, or None."""
    given = os.environ.get("BOLOKONI_LANG")
    lang = pick(given)
    if given and not lang:
        print(f"bolokoni: BOLOKONI_LANG={given!r} is not known. Use en, fr, bm or nqo", file=sys.stderr)
    return lang


def language():
    """Language for the screen: the one set, else that of the system, else English."""
    system = _mac_languages() if sys.platform == "darwin" else _windows_languages() if sys.platform == "win32" else []
    system += [os.environ.get(k) for k in ("LC_ALL", "LC_MESSAGES", "LANG")]
    return chosen() or next(filter(None, map(pick, system)), "en")


def say(lang, key, what=None):
    forms = TEXTS[lang].get(key) or TEXTS[lang]["work"]
    return forms[-1].replace("{}", str(what)) if what not in (None, "") else forms[0]


def number(lang, n):
    return str(n).translate({48 + i: 0x7C0 + i for i in range(10)}) if lang == "nqo" else str(n)


def own_words(folder, limit=2000):
    """What the user has written for every assistant in instructions.txt, or ""."""
    try:
        with open(os.path.join(folder, "instructions.txt"), encoding="utf-8-sig") as f:
            return f.read(limit).strip()
    except (OSError, UnicodeDecodeError):
        return ""


def instructions(folder=None):
    """For the assistant: the language that the user has chosen, and what they have written for it."""
    from .agents import state_dir
    lang, own = chosen(), own_words(folder or state_dir())
    return ((f" The user has chosen this language: {LANGUAGES[lang]}. Write to them in it." if lang else "")
            + (f" The user has written this for you, about how to use this computer: {own}" if own else ""))

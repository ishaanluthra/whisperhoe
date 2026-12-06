"""Hinglish text helpers: romanize Devanagari, normalise spellings, phonetic skeleton."""

import re

from rapidfuzz import fuzz

_DEVANAGARI = re.compile(r"[ऀ-ॿ]+")


def romanize(text: str) -> str:
    """Devanagari runs -> lowercase Roman letters ('खोलो' -> 'kholo'). Roman text is untouched."""
    if not _DEVANAGARI.search(text):
        return text

    from indic_transliteration import sanscript  # heavy import, only needed for Devanagari

    def conv(m: re.Match) -> str:
        out = sanscript.transliterate(m.group(0), sanscript.DEVANAGARI, sanscript.ITRANS)
        return re.sub(r"[^a-z0-9]", "", out.lower())

    return _DEVANAGARI.sub(conv, text)


def plain(text: str) -> str:
    """Lowercase, no sentence punctuation. Keeps it inside tokens: 5.30, don't, a@b.com, e-mail."""
    out = re.sub(r"[!?;\"\u201c\u201d\u2018\u2019()\[\]{}\u2026\u0964]", "", text)
    out = re.sub(r"(?<!\w)[.,:'/@-]+|[.,:'/@-]+(?!\w)", "", out)
    return re.sub(r"\s+", " ", out).strip().lower()


def norm_token(token: str) -> str:
    """Lowercase, letters/digits only, repeated letters collapsed ('kholoo' -> 'kholo')."""
    token = re.sub(r"[^a-z0-9]", "", token.lower())
    return re.sub(r"(.)\1+", r"\1", token)


def norm_phrase(text: str) -> str:
    return " ".join(t for t in (norm_token(w) for w in text.split()) if t)


def skel(text: str) -> str:
    """Rough phonetic key so 'krom' ~ 'chrome' and 'yutyub' ~ 'youtube'."""
    s = norm_phrase(text).replace(" ", "")
    s = s.replace("h", "")
    for a, b in (("c", "k"), ("q", "k"), ("w", "v"), ("z", "j"), ("x", "ks")):
        s = s.replace(a, b)
    s = re.sub(r"[aeiou]", "", s)
    return re.sub(r"(.)\1+", r"\1", s)


def similarity(a: str, b: str) -> float:
    """0-100 match between two short phrases, spelling- and phonetics-tolerant."""
    spelled = fuzz.ratio(norm_phrase(a), norm_phrase(b))
    sa, sb = skel(a), skel(b)
    phonetic = fuzz.ratio(sa, sb) * 0.97 if sa and sb else 0
    return max(spelled, phonetic)

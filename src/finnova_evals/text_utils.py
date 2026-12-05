"""Small, dependency-free text helpers shared by the retriever and evaluators."""
from __future__ import annotations

import re

STOPWORDS = set("""
a an the and or but if then so of to in on at for from by with without about as is are was were be been being
do does did done have has had having i me my mine we our you your yours he him his she her they them their it its
this that these those there here what which who whom whose when where why how can could should would will shall may
might must not no yes please tell give get let just also only any all some each every more most other such than too
very into over under after before up down out off again once am im i'm ive i've youre you're dont don't cant can't
isnt isn't wont won't per via much many one two three
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9%.,₹'-]*", re.I)
_NUM_RE = re.compile(r"(?<![\w-])(?:₹\s?)?\d[\d,]*(?:\.\d+)?\s?%?", re.I)


def stem(w: str) -> str:
    for suf in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "ied", "als", "al", "ed", "es", "s"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf in ("ies", "ied") else "")
    return w


def tokens(text: str, keep_numbers: bool = False) -> list[str]:
    out = []
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", text.lower())  # part-prepayment -> part prepayment
    for t in _TOKEN_RE.findall(text):
        t = t.strip(".,'-")
        if not t or t in STOPWORDS:
            continue
        if any(ch.isdigit() for ch in t):
            if keep_numbers:
                out.append(norm_number(t))
            continue  # numbers are handled by numbers()
        out.append(stem(t))
    return out


def content_set(text: str) -> set[str]:
    return set(tokens(text))


def norm_number(s: str) -> str:
    s = s.replace("₹", "").replace(",", "").replace(" ", "").strip()
    if s.endswith("%"):
        return s
    try:
        f = float(s)
        return str(int(f)) if f.is_integer() else str(f)
    except ValueError:
        return s


def numbers(text: str) -> set[str]:
    return {norm_number(m.group(0)) for m in _NUM_RE.finditer(text) if any(c.isdigit() for c in m.group(0))}


def sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text.replace("\n- ", ". ").replace("\n", " ")).strip()
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z₹\"'(])", text)
    return [p.strip() for p in parts if len(p.strip()) > 2]


def contains_phrase(text: str, phrase: str) -> bool:
    def n(s: str) -> str:
        s = s.lower().replace("₹", "").replace(",", "")
        return re.sub(r"\s+", " ", s)
    return n(phrase) in n(text)


def approx_tokens(text: str) -> int:
    """~4 characters per token: used for cost estimates in offline mode."""
    return max(1, round(len(text) / 4))

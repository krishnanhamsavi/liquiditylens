"""Number provenance guard.

Every number in LLM written text must exist in the computed facts, allowing for rounding. Facts
whose key ends in `_m` are in millions of dollars, so "$67.7M", "$67.7 million" and "67.7M" all
match a fact of 67.69 (`..._m`). Percentages match a fact equal to the percent or to its
fraction. Dates must match a date string in the facts exactly. Any number that matches nothing
is returned as unmatched, and the caller regenerates or falls back to a template.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from dataclasses import dataclass

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
LONG_DATE = re.compile(rf"\b({MONTHS})\s+(\d{{1,2}})(?:,\s*(\d{{4}}))?\b")
NUMBER = re.compile(
    r"(?P<dollar>\$)?\s?(?P<num>-?\d[\d,]*(?:\.\d+)?)\s?"
    r"(?P<unit>%|x\b|M\b|million\b|B\b|billion\b|K\b|thousand\b|bn\b|m\b)?",
    re.IGNORECASE,
)
SCALE = {"m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9, "bn": 1e9, "k": 1e3, "thousand": 1e3}


@dataclass(frozen=True)
class Found:
    raw: str
    value: float
    kind: str  # money, percent, ratio, plain, date
    tol: float


def _decimals(s: str) -> int:
    return len(s.split(".")[1]) if "." in s else 0


def extract(text: str) -> tuple[list[Found], str]:
    """Numbers in `text`, and the text with dates removed."""
    found: list[Found] = []
    for m in ISO_DATE.finditer(text):
        found.append(Found(m.group(0), 0.0, "date", 0.0))
    for m in LONG_DATE.finditer(text):
        found.append(Found(m.group(0), 0.0, "date", 0.0))
    stripped = LONG_DATE.sub(" ", ISO_DATE.sub(" ", text))
    for m in NUMBER.finditer(stripped):
        num = m.group("num").replace(",", "")
        unit = (m.group("unit") or "").lower()
        v = float(num)
        half = 0.5 * 10 ** (-_decimals(num))
        if unit in SCALE:
            found.append(Found(m.group(0).strip(), v * SCALE[unit], "money", half * SCALE[unit]))
        elif unit == "%":
            found.append(Found(m.group(0).strip(), v, "percent", half))
        elif unit == "x":
            found.append(Found(m.group(0).strip(), v, "ratio", half))
        elif m.group("dollar"):
            found.append(Found(m.group(0).strip(), v, "money", half))
        else:
            found.append(Found(m.group(0).strip(), v, "plain", half))
    return found, stripped


def _flatten(obj, prefix: str = "") -> Iterable[tuple[str, object]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _flatten(v, f"{prefix}{k}.")
    elif isinstance(obj, list | tuple):
        for i, v in enumerate(obj):
            yield from _flatten(v, f"{prefix}{i}.")
    else:
        yield prefix.rstrip("."), obj


def allowed_values(facts: dict) -> tuple[list[float], set[str], list[float]]:
    """General numbers, dates, and percent values (from `_pct` facts and "15%" inside strings)."""
    nums: list[float] = []
    pcts: list[float] = []
    dates: set[str] = set()
    for key, v in _flatten(facts):
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, int | float):
            leaf = key.split(".")[-1]
            nums.append(float(v))
            if leaf.endswith("_m"):
                nums.append(float(v) * 1e6)
            if leaf.endswith("_pct"):
                pcts.append(float(v))
        elif isinstance(v, dt.date):
            dates.add(v.isoformat())
            dates.add(f"{v:%B} {v.day}, {v.year}")
            dates.add(f"{v:%B} {v.day}")
        elif isinstance(v, str):
            if ISO_DATE.fullmatch(v):
                d = dt.date.fromisoformat(v)
                dates |= {v, f"{d:%B} {d.day}, {d.year}", f"{d:%B} {d.day}"}
            for m in NUMBER.finditer(LONG_DATE.sub(" ", ISO_DATE.sub(" ", v))):
                val = float(m.group("num").replace(",", ""))
                (pcts if m.group("unit") == "%" else nums).append(val)
    return nums, dates, pcts


def check(text: str, facts: dict) -> list[str]:
    """Return the raw strings of numbers in `text` that are not in `facts` (empty = pass)."""
    found, _ = extract(text)
    nums, dates, pcts = allowed_values(facts)
    bad = []
    for f in found:
        if f.kind == "date":
            if f.raw not in dates:
                bad.append(f.raw)
            continue
        candidates = [f.value, abs(f.value)]
        tol = f.tol + 1e-9
        if f.kind == "percent":
            # A percent matches a percent fact, or a fact stored as a fraction (0.15 for 15%).
            ok = any(abs(c - n) <= tol for c in candidates for n in pcts) or any(
                abs(c / 100 - n) <= tol / 100 for c in candidates for n in nums if abs(n) < 1
            )
        else:
            ok = any(abs(c - n) <= tol or abs(c + n) <= tol for c in candidates for n in nums)
        if not ok:
            bad.append(f.raw)
    return bad

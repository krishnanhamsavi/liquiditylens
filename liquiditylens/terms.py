"""Vendor payment terms.

The term string convention ("NET30", "2/10 NET30") and the discount window rule (a bill is
discount eligible when paid within the discount days of its bill date) are ported from the
sibling project close-copilot (close_copilot/generate/ap.py), as logged in DECISIONS.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERN = re.compile(r"^(?:(?P<disc>\d+(?:\.\d+)?)/(?P<disc_days>\d+)\s+)?NET\s*(?P<net>\d+)$")


@dataclass(frozen=True)
class Terms:
    net_days: int
    discount_rate: float = 0.0
    discount_days: int = 0

    @property
    def has_discount(self) -> bool:
        return self.discount_rate > 0

    def annualized_discount_cost(self) -> float:
        """Implied annual rate of skipping the discount: d/(1-d) x 365/(net - discount days)."""
        if not self.has_discount:
            return 0.0
        d = self.discount_rate
        return d / (1 - d) * 365 / (self.net_days - self.discount_days)


def parse_terms(s: str) -> Terms:
    m = _PATTERN.match(s.strip().upper())
    if not m:
        raise ValueError(f"unrecognised terms string: {s!r}")
    if m.group("disc"):
        return Terms(int(m.group("net")), float(m.group("disc")) / 100, int(m.group("disc_days")))
    return Terms(int(m.group("net")))


def discount_eligible(terms: Terms, days_after_bill: int) -> bool:
    return terms.has_discount and days_after_bill <= terms.discount_days

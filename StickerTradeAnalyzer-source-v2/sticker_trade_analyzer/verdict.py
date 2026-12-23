"""W / L / F / ? badge for a Trade Offer, seen from the current user's side."""
from __future__ import annotations

from .models import Rect, Sticker
from .trade_analyzer import analyze_trade

COLORS = {"W": "#35c46a", "L": "#e5484d", "F": "#f2c94c", "?": "#b8b8b8"}


def judge(given: list[Sticker | None], received: list[Sticker | None], unrecognized: bool = False) -> str | None:
    """One list entry per item copy. None means both offers are empty."""
    if unrecognized or any(s is None or not s.has_value for s in [*given, *received]):
        return "?"
    if not given and not received:
        return None
    return analyze_trade([(s, 1) for s in given], [(s, 1) for s in received]).status


def unexplained(zone: Rect, boxes, totals) -> bool:
    """True if some unrecognized blob is not just the game's TOTAL caption."""
    return any(not any(t.x <= zone.x + x + w // 2 <= t.x + t.width and
                       t.y <= zone.y + y + h // 2 <= t.y + t.height for t in totals)
               for x, y, w, h in boxes)


def badge_spot(zone: Rect, totals, screen_height: int) -> Rect:
    """Cover the TOTAL caption under an offer; without one, sit just below the area."""
    bottom = zone.y + zone.height
    near = [t for t in totals if zone.x <= t.x + t.width // 2 <= zone.x + zone.width
            and zone.y + zone.height // 2 <= t.y <= bottom + 3 * max(t.height, 20)]
    if near:
        t = min(near, key=lambda item: abs(item.y - bottom))
        width, height = max(t.width * 2, 110), max(t.height + 12, 36)
        x, y = t.x + t.width // 2 - width // 2, t.y + t.height // 2 - height // 2
    else:
        width, height = 110, 40
        x, y = zone.x + (zone.width - width) // 2, bottom + 4
    return Rect(x, max(0, min(y, screen_height - height)), width, height)

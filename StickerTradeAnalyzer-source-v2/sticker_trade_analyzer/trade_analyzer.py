from __future__ import annotations

from collections.abc import Iterable
import re

from .models import SideTotal, Sticker, TradeAnalysis

DEMAND_RANK = {"Low": 1.0, "Average": 2.0, "High": 3.0, "Hype": 4.0,
               "Низкий": 1.0, "Средний": 2.0, "Высокий": 3.0, "Хайп": 4.0}


def _demand_rank(value: str | None) -> float | None:
    if not value:
        return None
    if value in DEMAND_RANK:
        return DEMAND_RANK[value]
    match = re.fullmatch(r"([0-5](?:\.\d+)?)(?:/5)?", value.strip())
    return float(match.group(1)) if match else None


def _total(items: Iterable[tuple[Sticker, int]]) -> SideTotal:
    low = high = 0.0
    unpriced = 0
    weighted_demand = demand_count = 0.0
    for sticker, quantity in items:
        quantity = max(0, int(quantity))
        if quantity == 0:
            continue
        if sticker.has_value:
            low += sticker.value_low * quantity
            high += sticker.value_high * quantity
        else:
            unpriced += quantity
        rank = _demand_rank(sticker.demand)
        if rank is not None:
            weighted_demand += rank * quantity
            demand_count += quantity
    return SideTotal(low, high, unpriced,
                     weighted_demand / demand_count if demand_count else None)


def analyze_trade(side_a: Iterable[tuple[Sticker, int]],
                  side_b: Iterable[tuple[Sticker, int]]) -> TradeAnalysis:
    a, b = _total(side_a), _total(side_b)
    delta_low = b.low - a.high
    delta_high = b.high - a.low
    delta_mid = b.midpoint - a.midpoint
    base = max((a.midpoint + b.midpoint) / 2, 0.01)
    pct = delta_mid / base * 100
    tolerance = base * 0.10
    incomplete = bool(a.unpriced_count or b.unpriced_count)

    if not incomplete and delta_low > tolerance:
        status, confidence = "W", "Высокая"
        note = "Даже нижняя граница предложения B выше верхней границы A более чем на 10%."
    elif not incomplete and delta_high < -tolerance:
        status, confidence = "L", "Высокая"
        note = "Даже верхняя граница предложения B ниже нижней границы A более чем на 10%."
    elif incomplete:
        status, confidence = "F", "Низкая"
        note = "Есть предметы без цены; W/F/L рассчитан только по оценённым предметам."
    elif delta_low <= 0 <= delta_high:
        status, confidence = "F", "Средняя"
        note = "Диапазоны предложений пересекаются; точное равенство цены не предполагается."
    elif abs(delta_mid) <= tolerance:
        status, confidence = "F", "Средняя"
        note = "Разница средних значений находится в пределах 10%."
    elif delta_mid > 0:
        status, confidence = "W", "Средняя"
        note = "Среднее предложение B выше; диапазоны не дают высокой уверенности."
    else:
        status, confidence = "L", "Средняя"
        note = "Среднее предложение B ниже; диапазоны не дают высокой уверенности."

    if a.demand_mean is None or b.demand_mean is None:
        demand_signal = "Недостаточно данных о спросе"
    elif b.demand_mean - a.demand_mean >= 0.5:
        demand_signal = "Спрос выше у предметов, которые получает сторона A"
    elif a.demand_mean - b.demand_mean >= 0.5:
        demand_signal = "Спрос выше у предметов, которые отдаёт сторона A"
    else:
        demand_signal = "Спрос примерно одинаковый"

    return TradeAnalysis(status, delta_low, delta_high, pct, a, b, confidence,
                         demand_signal, note)


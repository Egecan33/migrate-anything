"""Shipping quotes, rewritten around a rate table with exact decimal arithmetic. A first port, not yet checked."""
from decimal import ROUND_HALF_UP, Decimal

RATES = {"TR": ("30", "4.5"), "EU": ("90", "12.25"), "US": ("140", "17.4")}


def quote(weight_kg, zone, express=False):
    if weight_kg < 0:
        raise ValueError("weight must be positive")
    base, per_kg = (Decimal(x) for x in RATES[zone.upper()])
    weight = Decimal(str(weight_kg))
    if weight >= 30:
        band, cost = "freight", base * 2 + per_kg * weight * Decimal("0.9")
    elif weight >= 5:
        band, cost = "parcel", base + per_kg * weight
    else:
        band, cost = "small", base + per_kg * 5
    if express:
        cost = cost * Decimal("1.35") + (250 if band == "freight" else 0)
    return {"band": band, "cost": float(cost.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)), "express": express}

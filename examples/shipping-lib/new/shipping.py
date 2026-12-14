"""Shipping quotes, rewritten around a rate table and checked against the legacy function with `mga compare`.

The arithmetic stays in binary floating point on purpose: the legacy quotes
were rounded from floats, and customers have those numbers on paper.
"""

RATES = {"TR": (30.0, 4.5), "EU": (90.0, 12.25), "US": (140.0, 17.4), "USA": (140.0, 17.4)}


def quote(weight_kg, zone, express=False):
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    zone = zone.strip().upper()
    if zone not in RATES:
        raise KeyError(zone)
    base, per_kg = RATES[zone]
    if weight_kg > 30:
        band, cost = "freight", base * 2 + per_kg * weight_kg * 0.9
    elif weight_kg > 5:
        band, cost = "parcel", base + per_kg * weight_kg
    else:
        band, cost = "small", base + per_kg * 5
    if express:
        cost = cost * 1.35 + (250 if band == "freight" else 0)
    return {"band": band, "cost": round(cost, 2), "express": bool(express)}

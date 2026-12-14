"""Legacy shipping quotes. Grew by accretion; every branch is somebody's special case."""


def quote(weight_kg, zone, express=False):
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    zone = zone.strip().upper()
    if zone == "TR":
        base = 30.0
        per_kg = 4.5
    elif zone == "EU":
        base = 90.0
        per_kg = 12.25
    elif zone == "US" or zone == "USA":
        base = 140.0
        per_kg = 17.4
    else:
        raise KeyError(zone)
    if weight_kg > 30:
        band = "freight"
        cost = base * 2 + per_kg * weight_kg * 0.9
    elif weight_kg > 5:
        band = "parcel"
        cost = base + per_kg * weight_kg
    else:
        band = "small"
        cost = base + per_kg * 5
    if express:
        cost = cost * 1.35
        if band == "freight":
            cost = cost + 250
    return {"band": band, "cost": round(cost, 2), "express": bool(express)}

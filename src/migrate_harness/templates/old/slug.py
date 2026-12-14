"""The old code: turns a title into a URL slug. Replace this folder with your own old implementation."""


def slugify(title):
    out = ""
    for ch in title.lower():
        if ch.isalnum():
            out += ch
        elif out and out[-1] != "-":
            out += "-"
    while out.endswith("-"):
        out = out[:-1]
    return out[:20]

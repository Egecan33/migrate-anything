"""The new code: the same job with a regular expression. `mga compare` shows where it is not the same job yet."""
import re


def slugify(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:20]

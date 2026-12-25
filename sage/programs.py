from __future__ import annotations

import re

# Only actual program Policies, Standards and Guidelines documents belong in the
# program picker. Amendments, moratoria, implementing guidelines, etc. share the
# curriculum_program category upstream and must be filtered out.
_PROGRAM_PREFIX_RE = re.compile(
    r"^(?:(?:2005\s+)?(?:minimum|revised|updated|enhanced|model)\s+)*"
    r"(?:policies|policy)\s*,?\s*(?:and\s+)?(?:standards?,?\s*)?"
    r"(?:and\s+)?(?:guidelines?)?\s*(?:\(psgs?\)|\(ps\))?\s*"
    r"(?:for|in|on|to|governing)?\s+(?P<rest>.*)$",
    re.I,
)
_DEGREE_RE = re.compile(
    r"\b(bachelor|master|doctor|doctorate|associate|diploma|juris\s+doctor)\b",
    re.I,
)
_NON_PROGRAM_REST_PREFIXES = (
    "the grant",
    "grant of",
    "the conduct",
    "conduct of",
    "the implementation",
    "implementation of",
    "the support",
    "support and development",
    "student internship",
    "the opening",
    "opening and",
    "the lifting",
    "lifting of",
)


def parse_program_title(title: str | None) -> str | None:
    """Return a clean program name for a real program PSG CMO, else None."""
    raw = (title or "").strip()
    if not raw:
        return None
    match = _PROGRAM_PREFIX_RE.match(raw)
    if not match:
        return None
    rest = match.group("rest").strip(' :-–—"“”')
    if not _DEGREE_RE.search(rest):
        return None
    if rest.lower().startswith(_NON_PROGRAM_REST_PREFIXES):
        return None

    name = re.sub(r"\s+effective\s+(?:academic\s+year|ay)\b.*$", "", rest, flags=re.I)
    name = re.sub(r"\s+for\s+(?:academic\s+year|ay)\b.*$", "", name, flags=re.I)
    name = re.sub(r"\s+(?:degree\s+)?programs?\s*$", "", name, flags=re.I)
    name = re.sub(r"\s+degree\s*$", "", name, flags=re.I)
    name = re.sub(r"^the\s+", "", name, flags=re.I)
    name = re.sub(r"\s+program\s*(?=\([^()]+\)\s*$)", " ", name, flags=re.I)
    name = re.sub(r"\s+programs?\s*$", "", name, flags=re.I)
    name = re.sub(r"\s*\(([^()]+)\)", r" (\1)", name)
    name = re.sub(r"\(\s+", "(", name)
    name = re.sub(r"\s+\)", ")", name)
    name = re.sub(r"\s+", " ", name).strip(" .;:,-")
    return name or None


def program_key(name: str) -> str:
    base = re.sub(r"\([^)^]*\)", " ", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", base).strip()


def select_programs(items: list[dict], limit: int = 20) -> list[dict]:
    """Filter to real program PSGs, clean titles, and keep the first per program."""
    selected: list[dict] = []
    seen: set[str] = set()
    for item in items:
        raw_title = item.get("title") or ""
        clean = parse_program_title(raw_title)
        if clean is None:
            continue
        key = program_key(clean)
        if key in seen:
            continue
        seen.add(key)
        shaped = dict(item)
        shaped["title"] = clean
        shaped["raw_title"] = raw_title
        selected.append(shaped)
        if len(selected) >= limit:
            break
    return selected

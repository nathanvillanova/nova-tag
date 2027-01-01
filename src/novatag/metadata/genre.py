"""Convert delimited store genre credits into individual multi-value entries."""

import re

# Exact source labels only. Do not split arbitrary punctuation: ampersands,
# slashes and commas can be part of legitimate genre names.
COMPOUND_GENRE_MAP: dict[str, list[str]] = {
    "r&b/hip-hop": ["R&B", "Hip-Hop"],
    "hip-hop/rap": ["Hip-Hop", "Rap"],
    "r&b/soul": ["R&B", "Soul"],
}


def genre_values(value: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Return individual genre values, splitting the standard semicolon separator."""
    if value is None:
        return []
    source_values = [value] if isinstance(value, str) else list(value)
    result: list[str] = []
    seen: set[str] = set()
    for source in source_values:
        if not isinstance(source, str) or not source.strip():
            continue
        # Semicolons and pipes are explicit list separators. A slash is
        # treated as a separator only when whitespace marks it as such;
        # unspaced forms are kept intact unless covered by the exact map.
        segments = re.split(r";|\||(?<=\s)/|/(?=\s)", source)
        for segment in segments:
            cleaned = segment.strip()
            if not cleaned:
                continue
            mapped = COMPOUND_GENRE_MAP.get(cleaned.casefold(), [cleaned])
            for genre in mapped:
                key = genre.casefold()
                if key not in seen:
                    result.append(genre)
                    seen.add(key)
    return result

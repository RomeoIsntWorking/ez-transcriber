"""Optional text filtering to strip hallucinated speaker labels or banned phrases."""

import re


def compile_patterns(banned_phrases: list[str] | None) -> tuple[re.Pattern, re.Pattern] | None:
    if not banned_phrases:
        return None
    cleaned = [p.strip() for p in banned_phrases if p and p.strip()]
    if not cleaned:
        return None
    names_pattern = "|".join(re.escape(n) for n in cleaned)
    # Pass 1: Strip from the very front of the line
    front = re.compile(rf"^\s*(?:(?:{names_pattern})[:：・\s]*)+")
    # Pass 2: Strip inline speaker tags (e.g., " ...が出てて 樋口 そうですよね")
    inline = re.compile(rf"(?<=\s)(?:{names_pattern})[:：\s]+")
    return front, inline


def filter_text_with_log(
    text: str,
    banned_phrases: list[str] | None = None,
    _patterns: tuple[re.Pattern, re.Pattern] | None = None,
) -> tuple[str, list[str]]:
    """Filter text and return (cleaned_text, list_of_removed_matches)."""
    clean = text.strip()
    if not clean:
        return "", []

    patterns = _patterns if _patterns is not None else compile_patterns(banned_phrases)
    if patterns is None:
        return " ".join(clean.split()), []

    front_pattern, inline_pattern = patterns
    removed: list[str] = []

    def _record(match: re.Match) -> str:
        token = match.group(0).strip(" :：・\t")
        if token:
            removed.append(token)
        return ""

    # 1. Kill line-start headers
    clean = front_pattern.sub(_record, clean)
    # 2. Kill inline tags inside multi-turn lines
    clean = inline_pattern.sub(_record, clean)
    # Clean up double spaces left behind
    return " ".join(clean.split()), removed


def filter_text(
    text: str,
    banned_phrases: list[str] | None = None,
    _patterns: tuple[re.Pattern, re.Pattern] | None = None,
) -> str:
    cleaned, _ = filter_text_with_log(text, banned_phrases=banned_phrases, _patterns=_patterns)
    return cleaned

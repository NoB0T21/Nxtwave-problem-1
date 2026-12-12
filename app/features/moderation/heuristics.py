import re

from app.features.moderation.base import ModerationDecision

_MAX_COMBINED_LENGTH = 5200
_MAX_URLS = 5

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction override phrase",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|system)\s+"
            r"(instructions?|prompts?|rules?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role/system prompt injection",
        re.compile(
            r"(\bsystem\s+prompt\s*:|\byou\s+are\s+now\b|<\|im_start\|>|\[INST\])",
            re.IGNORECASE,
        ),
    ),
    (
        "rule bypass phrase",
        re.compile(
            r"\b(do\s+not\s+follow|bypass|override)\s+(the\s+|your\s+)?(rules|instructions|safety)\b",
            re.IGNORECASE,
        ),
    ),
)

_ZERO_WIDTH_PATTERN = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_HIDDEN_HTML_PATTERN = re.compile(
    r"(<!--.*?-->|display\s*:\s*none|visibility\s*:\s*hidden)",
    re.IGNORECASE | re.DOTALL,
)
_URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)


def check_heuristics(title: str, content: str) -> ModerationDecision:
    """Run fast deterministic prompt-injection and abuse heuristics on post text."""
    combined = f"{title}\n{content}"

    if len(combined) > _MAX_COMBINED_LENGTH:
        return ModerationDecision(
            flagged=True,
            reason=f"Combined post length exceeds {_MAX_COMBINED_LENGTH} characters.",
            source="heuristics",
        )

    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(combined):
            return ModerationDecision(
                flagged=True,
                reason=f"Detected potential prompt injection ({label}).",
                source="heuristics",
            )

    if _ZERO_WIDTH_PATTERN.search(combined) or _HIDDEN_HTML_PATTERN.search(combined):
        return ModerationDecision(
            flagged=True,
            reason="Detected hidden text or invisible formatting pattern.",
            source="heuristics",
        )

    urls = _URL_PATTERN.findall(combined)
    if len(urls) > _MAX_URLS:
        return ModerationDecision(
            flagged=True,
            reason=f"Excessive URLs detected ({len(urls)} > {_MAX_URLS}).",
            source="heuristics",
        )

    return ModerationDecision(flagged=False)

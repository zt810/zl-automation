from __future__ import annotations
import re
import unicodedata
from typing import Any

# No canned replies are enabled or preloaded. Operators must configure their own rules.
DEFAULT_AUTO_REPLY_RULES: list[dict[str, Any]] = []


def normalize_text(value: str) -> str:
    value = (value or "").lower().replace("đ", "d")
    value = unicodedata.normalize("NFD", value)
    value = "".join(char for char in value if unicodedata.category(char) != "Mn")
    return re.sub(r"\s+", " ", value).strip()


def select_reply_rule(message: str, rules: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Match only configured, enabled answer rules; never invent an answer."""
    normalized_message = normalize_text(message)
    if len(normalized_message) < 2:
        return None

    best_rule: dict[str, Any] | None = None
    best_score = 0
    for rule in rules:
        if not rule.get("enabled", True):
            continue
        answer = str(rule.get("answer", "")).strip()
        if not answer:
            continue
        keywords = [normalize_text(str(item)) for item in rule.get("keywords", []) if str(item).strip()]
        matched = set()
        for keyword in keywords:
            if not keyword:
                continue
            # Single-word keywords must match a full word (e.g. "gia" must not
            # match the start of "gia han"); multi-word phrases use phrase matching.
            if " " in keyword:
                if keyword in normalized_message:
                    matched.add(keyword)
            elif re.search(rf"(?<![\w]){re.escape(keyword)}(?![\w])", normalized_message):
                matched.add(keyword)
        specific_matches = {
            keyword for keyword in matched
            if not any(keyword != other and re.search(rf"(?<![\w]){re.escape(keyword)}(?![\w])", other) for other in matched)
        }
        score = len(specific_matches)
        if score > best_score:
            best_score = score
            best_rule = rule
    return best_rule if best_score > 0 else None

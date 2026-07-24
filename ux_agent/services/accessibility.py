from enum import Enum


class WcagLevel(str, Enum):
    A = "A"
    AA = "AA"
    AAA = "AAA"


def normalize_level(level: str) -> str:
    if not isinstance(level, str):
        return WcagLevel.AA.value

    normalized = level.strip().upper()
    if normalized in {member.value for member in WcagLevel}:
        return normalized

    return WcagLevel.AA.value


def summarize_violations(violations: list[dict]) -> dict:
    return {
        "critical": sum(1 for v in violations if v.get("impact") == "critical"),
        "serious": sum(1 for v in violations if v.get("impact") == "serious"),
        "moderate": sum(1 for v in violations if v.get("impact") == "moderate"),
        "minor": sum(1 for v in violations if v.get("impact") == "minor"),
    }

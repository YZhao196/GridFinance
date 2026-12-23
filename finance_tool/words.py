"""Wording shared by every layer."""


def plural(n: float, one: str, many: str | None = None) -> str:
    """``"1 rule"``, ``"2 rules"``."""
    shown = f"{n:g}" if isinstance(n, float) else str(n)
    return f"{shown} {one if n == 1 else many or one + 's'}"

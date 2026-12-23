DIFFICULTIES = ("Easy", "Medium", "Hard")
_DIFFICULTY_NAMES = {difficulty.casefold(): difficulty for difficulty in DIFFICULTIES}


def normalize_difficulty(value: str | None) -> str | None:
    if not value:
        return None
    return _DIFFICULTY_NAMES.get(value.strip().casefold())

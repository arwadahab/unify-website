from django.conf import settings


SEASON_ORDER = {"Spring": 0, "Summer": 1, "Fall": 2}


def term_choices():
    choices = [f"{season} {year}" for year in range(2025, 2028) for season in ("Fall", "Spring", "Summer")]
    if settings.CURRENT_TERM not in choices:
        choices.append(settings.CURRENT_TERM)
    return choices


def current_term():
    return settings.CURRENT_TERM


def term_sort_key(term):
    try:
        season, year = term.rsplit(" ", 1)
        return int(year), SEASON_ORDER.get(season, len(SEASON_ORDER)), season, term
    except (AttributeError, ValueError):
        return 0, len(SEASON_ORDER) + 1, "", str(term)

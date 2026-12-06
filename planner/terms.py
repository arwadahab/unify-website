from django.utils import timezone


def term_choices():
    return [f"{season} {year}" for year in range(2025, 2028) for season in ("Fall", "Spring", "Summer")]


def current_term(today=None):
    today = today or timezone.localdate()
    if today.month == 1:
        return f"Fall {today.year - 1}"
    if today.month >= 9:
        return f"Fall {today.year}"
    if today.month >= 2 and today.month <= 6:
        return f"Spring {today.year}"
    return f"Summer {today.year}"

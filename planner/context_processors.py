from django.conf import settings
from django.utils import timezone


def sidebar_term(request):
    today = timezone.localdate()
    start = settings.SEMESTER_START
    weeks = settings.SEMESTER_WEEKS
    days_from_start = (today - start).days

    if days_from_start < 0:
        days_until_start = -days_from_start
        return {
            "sidebar_term": {
                "name": settings.CURRENT_TERM,
                "week": 0,
                "weeks": weeks,
                "percent": 0,
                "label": f"Starts in {days_until_start} days",
            },
        }

    week = min(days_from_start // 7 + 1, weeks)
    percent = round(week * 100 / weeks)
    label = "Term ended" if days_from_start >= weeks * 7 else f"Week {week} of {weeks}"
    return {
        "sidebar_term": {
            "name": settings.CURRENT_TERM,
            "week": week,
            "weeks": weeks,
            "percent": percent,
            "label": label,
        },
    }

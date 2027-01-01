from django.conf import settings
from django.utils import timezone

from .account_utils import get_user_code
from .models import SemesterConfig


def sidebar_term(request):
    today = timezone.localdate()
    semester = SemesterConfig.objects.first()
    start = semester.start_date if semester else settings.SEMESTER_START
    weeks = semester.duration_weeks if semester else settings.SEMESTER_WEEKS
    days_from_start = (today - start).days
    user_code = get_user_code(getattr(request, "user", None))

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
            "user_code": user_code,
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
        "user_code": user_code,
    }

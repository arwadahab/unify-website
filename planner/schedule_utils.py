from django.utils import timezone

from .terms import current_term, filter_term_queryset


DAY_ORDER = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]
# The Schedule only shows Sunday through Thursday. Keep this list in one place:
# the grid, the class form and the server-side day validation all use it.
SCHEDULE_DAYS = ["sun", "mon", "tue", "wed", "thu"]
DAY_LABELS = {
    "sun": "Sunday",
    "mon": "Monday",
    "tue": "Tuesday",
    "wed": "Wednesday",
    "thu": "Thursday",
    "fri": "Friday",
    "sat": "Saturday",
}
WEEKDAY_TO_DAY = {
    0: "mon",
    1: "tue",
    2: "wed",
    3: "thu",
    4: "fri",
    5: "sat",
    6: "sun",
}


def lectures_for_term(user, term):
    from .models import Lecture

    return filter_term_queryset(
        Lecture.objects.filter(subject__user=user), term, field="subject__term",
    ).select_related("subject", "subject__course")


def visible_lectures_for_term(user, term):
    """Schedule-facing lectures: Sunday-Thursday only. Weekend rows stay stored."""
    return lectures_for_term(user, term).filter(day_of_week__in=SCHEDULE_DAYS)


def group_by_day(lectures):
    grouped = {day: [] for day in DAY_ORDER}
    for lecture in lectures:
        grouped.setdefault(lecture.day_of_week, []).append(lecture)
    for day_lectures in grouped.values():
        day_lectures.sort(key=lambda lecture: lecture.start_time)
    return grouped


def find_conflicts(user, term, day, start, end, exclude_id=None):
    if day not in SCHEDULE_DAYS:
        return lectures_for_term(user, term).none()
    conflicts = visible_lectures_for_term(user, term).filter(
        day_of_week=day,
        start_time__lt=end,
        end_time__gt=start,
    )
    if exclude_id is not None:
        conflicts = conflicts.exclude(pk=exclude_id)
    return conflicts.order_by("start_time")


def today_lectures(user, date=None, term=None):
    date = date or timezone.localdate()
    term = term or current_term()
    day = WEEKDAY_TO_DAY[date.weekday()]
    if day not in SCHEDULE_DAYS:
        return visible_lectures_for_term(user, term).none()
    return visible_lectures_for_term(user, term).filter(day_of_week=day).order_by("start_time")

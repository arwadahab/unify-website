"""Shared helpers for the current-semester exam tabs and their date badges."""
from datetime import datetime, timedelta

from django.utils.formats import date_format, time_format

from .models import Exam
from .schedule_utils import SCHEDULE_DAYS, DAY_LABELS
from .terms import current_term, filter_term_queryset


# The tab keys, kinds, labels and empty messages live here so the URL, view,
# template and tests all agree on the same two exam types.
EXAM_TABS = {
    "midterms": {
        "kind": Exam.Kind.MIDTERM,
        "label": "Midterms",
        "empty_message": "No midterms in the current semester yet",
    },
    "finals": {
        "kind": Exam.Kind.FINAL,
        "label": "Finals",
        "empty_message": "No finals in the current semester yet",
    },
}

DAY_SHORT = {
    "sun": "Sun",
    "mon": "Mon",
    "tue": "Tue",
    "wed": "Wed",
    "thu": "Thu",
    "fri": "Fri",
    "sat": "Sat",
}
MONTH_SHORT = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun",
    7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec",
}
MONTH_LONG = {
    1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
    7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December",
}
WEEKEND_DAYS = ("fri", "sat")
WEEKDAY_TO_DAY = {6: "sun", 0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri", 5: "sat"}


def exams_for_term(user, term=None, kind=None):
    """User-scoped exams for a term, matched case-insensitively via the helper."""
    queryset = filter_term_queryset(
        Exam.objects.filter(subject__user=user).select_related("subject", "subject__course"),
        term or current_term(),
        field="subject__term",
    )
    if kind:
        queryset = queryset.filter(kind=kind)
    return queryset.order_by("date", "start_time", "pk")


def _time_label(value):
    return time_format(value, "H:i") if value else ""


def _week_start(value):
    # Sunday-start week. weekday(): Mon=0..Sun=6, so Sun goes back 0 days.
    return value - timedelta(days=(value.weekday() + 1) % 7)


def _day_number(value):
    # Windows-safe: never use %-d in strftime.
    return str(value.day)


def _short_date(value):
    return f"{_day_number(value)} {MONTH_SHORT[value.month]}"


def _long_date(value):
    return f"{DAY_LABELS[WEEKDAY_TO_DAY[value.weekday()]]} {value.day} {MONTH_LONG[value.month]}"


def _week_heading(start, end):
    if start.month == end.month and start.year == end.year:
        return f"{_day_number(start)} – {_day_number(end)} {MONTH_SHORT[end.month]} {end.year}"
    if start.year == end.year:
        return f"{_short_date(start)} – {_short_date(end)} {end.year}"
    return f"{_short_date(start)} {start.year} – {_short_date(end)} {end.year}"


def exam_badges(exams, now):
    """Attach display values to an already sorted list of exams.

    Completed exams show ``Done`` once their end time passes. Otherwise, the
    first exam counts down and later exams show the gap from the previous one.
    A date-only argument remains supported for calendar-only callers.
    """
    current_date = now.date() if isinstance(now, datetime) else now
    current_time = now.time().replace(tzinfo=None) if isinstance(now, datetime) else None
    items = []
    previous_date = None
    for index, exam in enumerate(exams):
        exam_done = exam.date < current_date or (
            exam.date == current_date
            and current_time is not None
            and exam.end_time is not None
            and current_time >= exam.end_time
        )
        if exam_done:
            badge_text = "Done"
            badge_kind = "countdown"
        elif index == 0:
            days = (exam.date - current_date).days
            if days < 0:
                badge_text = "Done"
            elif days == 0:
                badge_text = "Today"
            elif days == 1:
                badge_text = "Tomorrow"
            else:
                badge_text = f"In {days} days"
            badge_kind = "countdown"
        else:
            date_gap = (exam.date - previous_date).days
            if date_gap == 0:
                badge_text = "Same day"
            else:
                badge_text = f"{date_gap - 1}-day gap"
            badge_kind = "gap"

        start = _time_label(exam.start_time)
        end = _time_label(exam.end_time)
        time_label = f"{start} - {end}" if start and end else start or end
        items.append({
            "exam": exam,
            "badge_text": badge_text,
            "badge_kind": badge_kind,
            "date_label": date_format(exam.date, "D, j M Y"),
            "time_label": time_label,
        })
        previous_date = exam.date
    return items


def exam_calendar(exams, today):
    """Group badge-annotated exam items into Sunday-start calendar weeks.

    Returns week dicts containing only dates with exams. Weekend exams are
    attached to their week as compact extras.
    """
    items = exam_badges(exams, today)
    if not items:
        return []

    items_by_date = {}
    for item in items:
        items_by_date.setdefault(item["exam"].date, []).append(item)

    first_start = _week_start(items[0]["exam"].date)
    last_start = _week_start(items[-1]["exam"].date)
    weeks = []
    current = first_start
    while current <= last_start:
        week_end = current + timedelta(days=4)  # Sunday..Thursday
        week_dates = [current + timedelta(days=offset) for offset in range(5)]
        day_items = []
        has_exams = False
        for day_date in week_dates:
            day_key = WEEKDAY_TO_DAY[day_date.weekday()]
            exams_for_day = items_by_date.get(day_date, [])
            if exams_for_day:
                has_exams = True
                day_items.append({
                    "key": day_key,
                    "date": day_date,
                    "name": DAY_LABELS[day_key],
                    "short_name": DAY_SHORT[day_key],
                    "day_number": _day_number(day_date),
                    "month_short": MONTH_SHORT[day_date.month],
                    "header_label": f"{DAY_SHORT[day_key]} {_day_number(day_date)}",
                    "aria_label": _long_date(day_date),
                    "items": exams_for_day,
                })

        weekend_extras = []
        for offset, day_key in ((5, "fri"), (6, "sat")):
            day_date = current + timedelta(days=offset)
            for item in items_by_date.get(day_date, []):
                weekend_extras.append({
                    "item": item,
                    "day_key": day_key,
                    "name": DAY_LABELS[day_key],
                    "short_name": DAY_SHORT[day_key],
                    "day_number": _day_number(day_date),
                    "month_short": MONTH_SHORT[day_date.month],
                    "date_label": f"{DAY_SHORT[day_key]} {_short_date(day_date)}",
                    "aria_label": _long_date(day_date),
                })
                has_exams = True

        if has_exams:
            weeks.append({
                "start": current,
                "end": week_end,
                "heading": _week_heading(current, week_end),
                "days": day_items,
                "has_exams": has_exams,
                "weekend_extras": weekend_extras,
            })
        current += timedelta(days=7)

    return weeks

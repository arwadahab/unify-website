"""Find the reminders that should be shown to a user right now.

A reminder is "due" from (start - remind_before_minutes) until the start itself.
Lectures repeat every week, so we look for the next time each lecture happens.
Nothing is stored in the database: the browser asks every minute and
remembers by itself which reminders it has already shown.
"""
from datetime import datetime, timedelta

from django.urls import reverse
from django.utils import timezone

from .assessment_utils import upcoming_assessments
from .dashboard_utils import dashboard_due_label
from .schedule_utils import WEEKDAY_TO_DAY, lectures_for_term
from .terms import current_term, filter_term_queryset


def next_lecture_start(lecture, now):
    """Return the next start of a weekly lecture (aware datetime), after now."""
    today = timezone.localtime(now).date()
    # Check today and the next 7 days; the lecture day appears once in them.
    for offset in range(8):
        day = today + timedelta(days=offset)
        if WEEKDAY_TO_DAY[day.weekday()] != lecture.day_of_week:
            continue
        start = timezone.make_aware(datetime.combine(day, lecture.start_time))
        if start > now:
            return start
    return None


def _is_due(start, minutes, now):
    """True when now is inside the reminder window [start - minutes, start)."""
    return start - timedelta(minutes=minutes) <= now < start


def lecture_reminders(user, now):
    reminders = []
    lectures = lectures_for_term(user, current_term()).filter(remind_before_minutes__isnull=False)
    for lecture in lectures:
        start = next_lecture_start(lecture, now)
        if start is None or not _is_due(start, lecture.remind_before_minutes, now):
            continue
        room = f" · {lecture.room}" if lecture.room else ""
        reminders.append({
            # The start time is part of the key, so next week's lecture is a new reminder.
            "key": f"lecture-{lecture.pk}-{start.isoformat()}",
            "title": f"{lecture.get_kind_display()}: {lecture.subject.course.name}",
            "body": f"Starts {dashboard_due_label(start)}{room}",
            "url": reverse("schedule"),
            "starts_at": start.isoformat(),
        })
    return reminders


def assessment_reminders(user, now):
    reminders = []
    assessments = filter_term_queryset(
        upcoming_assessments(user, now=now), current_term(), field="subject__term",
    ).filter(remind_before_minutes__isnull=False)
    for assessment in assessments:
        if not _is_due(assessment.due_at, assessment.remind_before_minutes, now):
            continue
        # Local (Cairo) time, the same format as the lecture keys.
        due = timezone.localtime(assessment.due_at)
        reminders.append({
            # If the due date is edited, the key changes and the new reminder shows again.
            "key": f"assessment-{assessment.pk}-{due.isoformat()}",
            "title": f"{assessment.get_type_display()}: {assessment.title}",
            "body": f"{assessment.subject.course.code} · Due {dashboard_due_label(due)}",
            "url": reverse("assessments"),
            "starts_at": due.isoformat(),
        })
    return reminders


def due_reminders(user, now=None):
    """All reminders for this user that are due now, soonest first."""
    now = now or timezone.now()
    reminders = lecture_reminders(user, now) + assessment_reminders(user, now)
    reminders.sort(key=lambda reminder: reminder["starts_at"])
    return reminders

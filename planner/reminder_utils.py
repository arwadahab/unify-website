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
from .schedule_utils import SCHEDULE_DAYS, WEEKDAY_TO_DAY, lectures_for_term
from .terms import current_term, filter_term_queryset
from .models import Task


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


def _reminder_texts(kind, name, when, room=""):
    """Full sentences, plus their parts so the page can isolate user text."""
    return {
        "title": f"{kind}: {name}",
        "body": f"{when} · {room}" if room else when,
        "kind": kind,
        "name": name,
        "when": when,
        "room": room,
    }


def lecture_reminders(user, now):
    reminders = []
    lectures = lectures_for_term(user, current_term()).filter(
        remind_before_minutes__isnull=False,
        day_of_week__in=SCHEDULE_DAYS,
    )
    for lecture in lectures:
        start = next_lecture_start(lecture, now)
        if start is None or not _is_due(start, lecture.remind_before_minutes, now):
            continue
        reminders.append({
            # The start time is part of the key, so next week's lecture is a new reminder.
            "key": f"lecture-{lecture.pk}-{start.isoformat()}",
            **_reminder_texts(
                lecture.get_kind_display(), lecture.subject.course.name,
                f"Starts {dashboard_due_label(start)}", lecture.room,
            ),
            "url": reverse("schedule"),
            "starts_at": start.isoformat(),
        })
    return reminders


def exam_reminders(user, now):
    reminders = []
    from django.db import connection
    from .models import Exam
    if Exam._meta.db_table not in connection.introspection.table_names():
        return reminders
    exams = filter_term_queryset(
        Exam.objects.filter(subject__user=user, remind_before_minutes__isnull=False, start_time__isnull=False),
        current_term(), field="subject__term",
    ).select_related("subject", "subject__course")
    for exam in exams:
        start = timezone.make_aware(datetime.combine(exam.date, exam.start_time))
        if not _is_due(start, exam.remind_before_minutes, now):
            continue
        reminders.append({
            "key": f"exam-{exam.pk}-{timezone.localtime(start).isoformat()}",
            **_reminder_texts(
                exam.get_kind_display(), exam.subject.course.name,
                f"{exam.subject.course.code} · {dashboard_due_label(start)}",
            ),
            "url": reverse("schedule_midterms") if exam.kind == Exam.Kind.MIDTERM else reverse("schedule_finals"),
            "starts_at": timezone.localtime(start).isoformat(),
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
            **_reminder_texts(
                assessment.get_type_display(), assessment.title,
                f"{assessment.subject.course.code} · Due {dashboard_due_label(due)}",
            ),
            "url": reverse("assessments"),
            "starts_at": due.isoformat(),
        })
    return reminders


def task_reminders(user, now):
    reminders = []
    tasks = Task.objects.filter(
        user=user,
        is_done=False,
        due_at__isnull=False,
        remind_before_minutes__isnull=False,
        due_at__gte=now,
    )
    for task in tasks:
        if not _is_due(task.due_at, task.remind_before_minutes, now):
            continue
        due = timezone.localtime(task.due_at)
        reminders.append({
            "key": f"task-{task.pk}-{due.isoformat()}",
            **_reminder_texts("Task", task.title, f"Due {dashboard_due_label(due)}"),
            "url": reverse("todo"),
            "starts_at": due.isoformat(),
        })
    return reminders


def due_reminders(user, now=None):
    """All reminders for this user that are due now, soonest first."""
    now = now or timezone.now()
    reminders = (
        lecture_reminders(user, now)
        + assessment_reminders(user, now)
        + exam_reminders(user, now)
        + task_reminders(user, now)
    )
    reminders.sort(key=lambda reminder: reminder["starts_at"])
    return reminders

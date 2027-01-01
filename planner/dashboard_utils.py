from django.db import connection
from django.utils import timezone

from .assessment_utils import overdue_assessments, upcoming_assessments
from .gpa_utils import gpa_summary, round_gpa, with_starting_point
from .exams import exams_for_term
from .models import Exam, GPAStart, Note, Subject, Task
from .schedule_utils import today_lectures
from .terms import current_term, filter_term_queryset


def _time_label(value):
    hour = value.hour % 12 or 12
    suffix = "AM" if value.hour < 12 else "PM"
    return f"{hour}:{value.minute:02d} {suffix}"


def _due_label(value, now):
    due = timezone.localtime(value)
    return f"{due.strftime('%A, %B')} {due.day} · {_time_label(due)}"


def dashboard_due_label(value):
    due = timezone.localtime(value)
    return f"{due.strftime('%a, %b')} {due.day} · {_time_label(due)}"


def time_left_label(due_at, now):
    """Return (countdown, urgency) using the rules mirrored by countdown.js.

    Future values show days/hours at one day or more, hours/minutes below one
    day, and minutes below one hour. Future values over three days are gray,
    within three days yellow, and within 24 hours red. Past values are red;
    the first hour is "Due now", then the same units are used for overdue.
    """
    seconds = (due_at - now).total_seconds()
    level = "red" if seconds <= 24 * 60 * 60 else "yellow" if seconds <= 3 * 24 * 60 * 60 else "gray"
    if seconds <= 0:
        elapsed = -seconds
        if elapsed <= 60 * 60:
            return "Due now", "red"
        seconds = elapsed
        prefix = "Overdue by "
    else:
        prefix = ""

    total_minutes = int(seconds // 60)
    if total_minutes >= 24 * 60:
        text = f"{total_minutes // (24 * 60)}d {(total_minutes % (24 * 60)) // 60}h"
    elif total_minutes >= 60:
        text = f"{total_minutes // 60}h {total_minutes % 60}m"
    else:
        text = f"{total_minutes}m"
    return (f"{prefix}{text}" if prefix else f"{text} left"), level


def get_today_lectures(user):
    lectures = today_lectures(user)
    return [{
        "subject": lecture.subject.name,
        "kind": lecture.get_kind_display(),
        "start_time": _time_label(lecture.start_time),
        "end_time": _time_label(lecture.end_time),
        "room": lecture.room,
    } for lecture in lectures]


def get_gpa_card(user):
    subjects = Subject.objects.filter(user=user).select_related("course")
    summary = gpa_summary((subject.letter_grade, subject.course.credits) for subject in subjects)
    starting_point = GPAStart.objects.filter(user=user).first()
    if starting_point:
        summary = with_starting_point(summary, starting_point.credits, starting_point.gpa)
    has_grades = summary["subject_count"] > 0 or bool(starting_point and starting_point.credits)
    return {
        "gpa": f"{round_gpa(summary['gpa']):.2f}" if has_grades and summary["gpa"] is not None else "—",
        "credits": summary["credits"],
        "has_grades": has_grades,
    }


def get_upcoming_deadlines(user):
    now = timezone.now()
    upcoming_query = filter_term_queryset(
        upcoming_assessments(user, now=now), current_term(), field="subject__term",
    )
    upcoming = [{
        "title": item.title,
        "subject": f"{item.subject.course.code} · {item.subject.course.name}",
        "type": item.get_type_display(),
        "due_label": dashboard_due_label(item.due_at),
        "due_iso": timezone.localtime(item.due_at).isoformat(),
        "weight": item.weight,
        "short_note": item.short_note,
        "countdown": time_left_label(item.due_at, now)[0],
        "urgency": time_left_label(item.due_at, now)[1],
        "url": "/assignments/",
    } for item in upcoming_query[:5]]
    overdue_count = filter_term_queryset(
        overdue_assessments(user, now=now), current_term(), field="subject__term",
    ).count()
    return {"items": upcoming, "overdue_count": overdue_count}


def get_upcoming_exams(user):
    """Return the next two current-term exams in chronological order."""
    now = timezone.localtime()
    today = now.date()
    current_time = now.time().replace(tzinfo=None)
    result = {"items": []}
    if Exam._meta.db_table not in connection.introspection.table_names():
        return result
    exams = exams_for_term(user, current_term()).filter(date__gte=today).order_by("date", "start_time", "pk")[:2]
    for exam in exams:
        due_label = f"{exam.date.strftime('%a, %b')} {exam.date.day}"
        if exam.start_time:
            due_label = f"{due_label} · {_time_label(exam.start_time)}"
        days = (exam.date - today).days
        exam_done_today = days == 0 and exam.end_time and current_time >= exam.end_time
        countdown = "Done" if exam_done_today else "Today" if days == 0 else "Tomorrow" if days == 1 else f"In {days} days"
        urgency = "gray" if exam_done_today else "red" if days <= 1 else "yellow" if days <= 3 else "gray"
        result["items"].append({
            "subject": f"{exam.subject.course.code} · {exam.subject.course.name}",
            "kind": exam.get_kind_display(),
            "due_label": due_label,
            "countdown": countdown,
            "urgency": urgency,
            "url": "/schedule/midterms/" if exam.kind == Exam.Kind.MIDTERM else "/schedule/finals/",
        })
    return result


def get_pending_tasks(user):
    now = timezone.now()
    tasks = sorted(
        Task.objects.filter(user=user, is_done=False),
        key=lambda task: (task.due_at is None, task.due_at or now, task.id),
    )[:3]
    return [{
        "title": task.title,
        "priority": task.priority,
        "priority_label": task.get_priority_display(),
        "due_label": dashboard_due_label(task.due_at) if task.due_at else "",
        "due_iso": timezone.localtime(task.due_at).isoformat() if task.due_at else "",
        "countdown": time_left_label(task.due_at, now)[0] if task.due_at else "",
        "urgency": time_left_label(task.due_at, now)[1] if task.due_at else "",
    } for task in tasks]


def get_recent_notes(user):
    notes = filter_term_queryset(
        Note.objects.filter(user=user, subject__user=user), current_term(), field="subject__term",
    ).select_related(
        "subject", "subject__course",
    ).order_by("-updated_at", "-pk")[:3]
    return [{
        "note": note,
        "title": note.title or next((line.strip() for line in note.body.splitlines() if line.strip()), "Untitled note")[:150],
        "preview": note.body[:120],
        "subject": f"{note.subject.course.code} · {note.subject.course.name}",
    } for note in notes]


def build_dashboard_context(user):
    return {
        "today_lectures": get_today_lectures(user),
        "gpa_card": get_gpa_card(user),
        "upcoming_deadlines": get_upcoming_deadlines(user),
        "upcoming_exams": get_upcoming_exams(user),
        "pending_tasks": get_pending_tasks(user),
        "recent_notes": get_recent_notes(user),
    }

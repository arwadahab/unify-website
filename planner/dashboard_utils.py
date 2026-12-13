from django.utils import timezone

from .assessment_utils import overdue_assessments, upcoming_assessments
from .gpa_utils import gpa_summary, round_gpa, with_starting_point
from .models import GPAStart, Note, Subject, Task
from .schedule_utils import today_lectures
from .terms import current_term, filter_term_queryset


def _time_label(value):
    hour = value.hour % 12 or 12
    suffix = "AM" if value.hour < 12 else "PM"
    return f"{hour}:{value.minute:02d} {suffix}"


def _due_label(value, now):
    due = timezone.localtime(value)
    today = timezone.localtime(now).date()
    return f"{due.strftime('%A, %B')} {due.day} · {_time_label(due)}"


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
    today = timezone.localtime(now).date()
    upcoming_query = filter_term_queryset(
        upcoming_assessments(user, now=now), current_term(), field="subject__term",
    )
    upcoming = [{
        "title": item.title,
        "subject": f"{item.subject.course.code} · {item.subject.course.name}",
        "type": item.get_type_display(),
        "due_label": _due_label(item.due_at, now),
        "weight": item.weight,
        "short_note": item.short_note,
        "urgency": (
            "red" if timezone.localtime(item.due_at).date() == today else
            "yellow" if (timezone.localtime(item.due_at).date() - today).days <= 3 else
            "gray"
        ),
    } for item in upcoming_query[:5]]
    overdue_count = filter_term_queryset(
        overdue_assessments(user, now=now), current_term(), field="subject__term",
    ).count()
    return {"items": upcoming, "overdue_count": overdue_count}


def get_pending_tasks(user):
    return list(Task.objects.filter(user=user, is_done=False).order_by("due_at", "id")[:3])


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
        "pending_tasks": get_pending_tasks(user),
        "recent_notes": get_recent_notes(user),
    }

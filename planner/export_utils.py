from django.apps import apps
from django.db import connection

from .models import Assessment, Exam, GPASnapshot, GPAStart, Lecture, Subject, Task
from .schedule_utils import SCHEDULE_DAYS


def _iso(value):
    return value.isoformat() if value is not None else None


def build_user_export(user):
    """Return a JSON-serializable export containing only records owned by user."""
    exam_table_exists = Exam._meta.db_table in connection.introspection.table_names()
    subjects = list(Subject.objects.filter(user=user).select_related("course").order_by("pk"))
    subject_ids = [subject.pk for subject in subjects]
    data = {
        "profile": {
            "username": user.username,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
        },
        "subjects": [
            {
                "id": subject.pk,
                "course_code": subject.course.code,
                "course_name": subject.course.name,
                "credits": subject.course.credits,
                "term": subject.term,
                "instructor": subject.instructor,
                "letter_grade": subject.letter_grade,
            }
            for subject in subjects
        ],
        "lectures": [
            {
                "id": lecture.pk,
                "subject_id": lecture.subject_id,
                "kind": lecture.kind,
                "day_of_week": lecture.day_of_week,
                "start_time": _iso(lecture.start_time),
                "end_time": _iso(lecture.end_time),
                "room": lecture.room,
                "remind_before_minutes": lecture.remind_before_minutes,
            }
            for lecture in Lecture.objects.filter(subject__user=user, day_of_week__in=SCHEDULE_DAYS).order_by("pk")
        ],
        "exams": [
            {
                "id": exam.pk,
                "subject_id": exam.subject_id,
                "kind": exam.kind,
                "date": _iso(exam.date),
                "start_time": _iso(exam.start_time),
                "end_time": _iso(exam.end_time),
                "room": exam.room,
                "remind_before_minutes": exam.remind_before_minutes,
            }
            for exam in Exam.objects.filter(subject__user=user).order_by("pk")
        ] if exam_table_exists else [],
        "assessments": [
            {
                "id": assessment.pk,
                "subject_id": assessment.subject_id,
                "title": assessment.title,
                "type": assessment.type,
                "due_at": _iso(assessment.due_at),
                "weight": str(assessment.weight) if assessment.weight is not None else None,
                "status": assessment.status,
                "short_note": assessment.short_note,
                "remind_before_minutes": assessment.remind_before_minutes,
            }
            for assessment in Assessment.objects.filter(subject__user=user).order_by("pk")
        ],
        "tasks": [
            {
                "id": task.pk,
                "title": task.title,
                "priority": task.priority,
                "due_at": _iso(task.due_at),
                "is_done": task.is_done,
            }
            for task in Task.objects.filter(user=user).order_by("pk")
        ],
        "gpa_start": None,
        "gpa_snapshots": [
            {
                "label": snapshot.label,
                "gpa": str(snapshot.gpa),
                "total_credits": str(snapshot.total_credits),
                "quality_points": str(snapshot.quality_points),
                "created_at": _iso(snapshot.created_at),
            }
            for snapshot in GPASnapshot.objects.filter(user=user)
        ],
    }
    try:
        starting_point = GPAStart.objects.get(user=user)
        data["gpa_start"] = {
            "credits": str(starting_point.credits),
            "gpa": str(starting_point.gpa),
            "updated_at": _iso(starting_point.updated_at),
        }
    except GPAStart.DoesNotExist:
        pass

    try:
        Note = apps.get_model("planner", "Note")
    except LookupError:
        Note = None
    if Note is not None and Note._meta.db_table in connection.introspection.table_names():
        data["notes"] = [
            {
                "id": note.pk,
                "subject_id": note.subject_id,
                "lecture_id": note.lecture_id,
                "title": note.title,
                "body": note.body,
                "created_at": _iso(note.created_at),
                "updated_at": _iso(note.updated_at),
            }
            for note in Note.objects.filter(user=user, subject_id__in=subject_ids).order_by("pk")
        ]
    return data

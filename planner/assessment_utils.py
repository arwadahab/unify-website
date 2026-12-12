from datetime import timedelta

from django.utils import timezone


def upcoming_assessments(user, now=None, days=None, limit=None):
    from .models import Assessment

    now = now or timezone.now()
    assessments = Assessment.objects.filter(
        subject__user=user,
        status=Assessment.Status.PENDING,
        due_at__gt=now,
    ).select_related("subject", "subject__course").order_by("due_at", "pk")
    if days is not None:
        assessments = assessments.filter(due_at__lte=now + timedelta(days=days))
    if limit is not None:
        assessments = assessments[:limit]
    return assessments


def overdue_assessments(user, now=None):
    from .models import Assessment

    now = now or timezone.now()
    return Assessment.objects.filter(
        subject__user=user,
        status=Assessment.Status.PENDING,
        due_at__lt=now,
    ).select_related("subject", "subject__course").order_by("due_at", "pk")


def due_date_label(due_at, now=None, overdue=False):
    if not due_at:
        return ""

    due = timezone.localtime(due_at)
    today = timezone.localtime(now).date() if now is not None else timezone.localdate()
    if overdue:
        return f"Overdue · {due.strftime('%b %-d')}"
    if due.date() == today:
        return f"Today, {due.strftime('%-I:%M %p')}"
    if due.date() == today + timedelta(days=1):
        return "Tomorrow"
    return due.strftime("%b %-d")

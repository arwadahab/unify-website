import json
import re
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.conf import settings as django_settings
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.db import connection, transaction
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode, url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.dateparse import parse_datetime

from .forms import AssessmentForm, DeleteAccountForm, ExamForm, GPAStartForm, GPASnapshotForm, LectureForm, NoteForm, ProfileForm, SignUpForm, SubjectForm
from .grades import GRADE_CHOICES, POINTS, counts_in_gpa, points_for
from .gpa_utils import by_term_breakdown, gpa_summary, round_gpa, with_starting_point
from .models import Assessment, Course, Exam, GPAStart, GPASnapshot, Lecture, Note, SemesterConfig, Subject, Task, UserProfile
from .assessment_utils import upcoming_assessments
from .catalog import build_catalog_payload
from .schedule_utils import DAY_LABELS, DAY_ORDER, SCHEDULE_DAYS, WEEKDAY_TO_DAY, group_by_day, lectures_for_term, visible_lectures_for_term
from .terms import canonical_term, current_term, current_term_subjects, filter_term_queryset, is_current_term, same_term, term_choices, term_sort_key, total_subject_credit_hours, unique_terms
from .dashboard_utils import build_dashboard_context
from .export_utils import build_user_export
from .exams import EXAM_TABS, exam_badges, exam_calendar, exams_for_term
from .reminder_utils import due_reminders

NAV_ITEMS = [
    ("dashboard", "Dashboard", "fa-house", "dashboard"),
    ("subjects", "Subjects", "fa-book-open", "subjects"),
    ("schedule", "Schedule", "fa-calendar-days", "schedule"),
    ("assignments", "Quizzes & Assignments", "fa-file-lines", "assessments"),
    ("todo", "To-do", "fa-check", "todo"),
    ("gpa", "GPA Calculator", "fa-calculator", "gpa"),
    ("notes", "Notes", "fa-note-sticky", "notes"),
    ("settings", "Settings", "fa-gear", "settings"),
]
PAGE_DETAILS = {
    "subjects": ("Subjects", "Your courses this semester"),
    "schedule": ("Schedule", "Your weekly class schedule"),
    "assignments": ("Quizzes & Assignments", "Track your coursework"),
    "gpa": ("GPA Calculator", "Monitor your academic progress"),
}


@login_required
def dashboard(request):
    context = build_dashboard_context(request.user)
    context.update({"active_page": "dashboard", "page_title": "Dashboard", "page_subtitle": current_term(), "nav_items": NAV_ITEMS})
    return render(request, "planner/dashboard.html", context)


@login_required
def page(request, page_name):
    title, subtitle = PAGE_DETAILS[page_name]
    return render(request, f"planner/{page_name}.html", {"active_page": page_name, "page_title": title, "page_subtitle": subtitle, "nav_items": NAV_ITEMS})


def _account_counts(user):
    subject_ids = Subject.objects.filter(user=user).values("pk")
    note_table_exists = Note._meta.db_table in connection.introspection.table_names()
    exam_table_exists = Exam._meta.db_table in connection.introspection.table_names()
    schedule_lecture_count = Lecture.objects.filter(subject__user=user, day_of_week__in=SCHEDULE_DAYS).count()
    exam_count = Exam.objects.filter(subject__user=user).count() if exam_table_exists else 0
    return {
        "subjects": Subject.objects.filter(user=user).count(),
        "lectures": schedule_lecture_count,
        "assessments_pending": Assessment.objects.filter(subject__user=user, status=Assessment.Status.PENDING).count(),
        "assessments_done": Assessment.objects.filter(subject__user=user, status=Assessment.Status.DONE).count(),
        "tasks": Task.objects.filter(user=user).count(),
        "notes": Note.objects.filter(user=user, subject_id__in=subject_ids).count() if note_table_exists else 0,
        "gpa_snapshots": GPASnapshot.objects.filter(user=user).count(),
        "gpa_start": GPAStart.objects.filter(user=user).count(),
        "exams": exam_count,
        "schedule_items": schedule_lecture_count + exam_count,
    }


@login_required
def settings_page(request):
    profile_form = ProfileForm(request.POST or None, instance=request.user) if request.method == "POST" and request.POST.get("form_action") == "profile" else ProfileForm(instance=request.user)
    delete_form = DeleteAccountForm()
    deletion_error = ""

    if request.method == "POST":
        action = request.POST.get("form_action")
        if action == "profile":
            profile_form = ProfileForm(request.POST, instance=request.user)
            if profile_form.is_valid():
                profile_form.save()
                messages.success(request, "Your profile has been updated.")
                return redirect("settings")
        elif action == "delete":
            delete_form = DeleteAccountForm(request.POST)
            if request.user.is_staff or request.user.is_superuser:
                deletion_error = "Staff and administrator accounts cannot be deleted from this page."
            elif delete_form.is_valid():
                if request.user.check_password(delete_form.cleaned_data["password"]):
                    request.user.delete()
                    logout(request)
                    messages.success(request, "Your account has been deleted.")
                    return redirect("login")
                deletion_error = "The password you entered is incorrect. Your account was not deleted."

    semester = SemesterConfig.objects.first()
    context = {
        "active_page": "settings",
        "page_title": "Settings",
        "page_subtitle": "Manage your account",
        "nav_items": NAV_ITEMS,
        "profile_form": profile_form,
        "delete_form": delete_form,
        "deletion_error": deletion_error,
        "account_counts": _account_counts(request.user),
        "total_credit_hours": total_subject_credit_hours(request.user),
        "current_term_name": current_term(),
        "semester_start": semester.start_date if semester else django_settings.SEMESTER_START,
        "semester_weeks": semester.duration_weeks if semester else django_settings.SEMESTER_WEEKS,
        "deletion_blocked": request.user.is_staff or request.user.is_superuser,
    }
    return render(request, "planner/settings.html", context)


@login_required
def reminders_due(request):
    # reminders.js calls this every minute and shows each reminder once.
    return JsonResponse({"reminders": due_reminders(request.user)})


@login_required
def export_my_data(request):
    filename = slugify(request.user.username) or "user"
    response = HttpResponse(json.dumps(build_user_export(request.user), ensure_ascii=False, indent=2), content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="unify-export-{filename}.json"'
    return response


@login_required
def notes_list(request):
    subjects = list(current_term_subjects(request.user).order_by("course__name"))
    term_subjects = subjects
    selected_subject = request.GET.get("subject", "")
    subject_ids = {str(subject.pk) for subject in term_subjects}
    if selected_subject not in subject_ids:
        selected_subject = ""

    lectures = Lecture.objects.filter(subject__user=request.user, subject_id=selected_subject, day_of_week__in=SCHEDULE_DAYS).select_related(
        "subject", "subject__course",
    ).order_by("day_of_week", "start_time") if selected_subject else Lecture.objects.none()
    selected_lecture = request.GET.get("lecture", "")
    lecture_ids = {str(lecture.pk) for lecture in lectures}
    if not selected_subject or selected_lecture not in lecture_ids:
        selected_lecture = ""

    scope = request.GET.get("scope", "all")
    if scope not in {"all", "whole", "lecture"}:
        scope = "all"
    search_query = request.GET.get("q", "").strip()
    notes = Note.objects.filter(user=request.user, subject__user=request.user).select_related(
        "subject", "subject__course", "lecture",
    )
    notes = notes.filter(subject__in=current_term_subjects(request.user))
    if selected_subject:
        notes = notes.filter(subject_id=selected_subject)
    if selected_lecture:
        notes = notes.filter(lecture_id=selected_lecture)
    if scope == "whole":
        notes = notes.filter(lecture__isnull=True)
    elif scope == "lecture":
        notes = notes.filter(lecture__isnull=False)
    if search_query:
        notes = notes.filter(Q(title__icontains=search_query) | Q(body__icontains=search_query))

    note_cards = []
    for note in notes:
        lecture_badge = ""
        if note.lecture_id:
            lecture_badge = f"{note.lecture.get_day_of_week_display()} · {note.lecture.start_time:%H:%M} · {note.lecture.get_kind_display()}"
        note_cards.append({
            "note": note,
            "lecture_badge": lecture_badge,
        })

    filter_query = request.GET.urlencode()
    return render(request, "planner/notes.html", {
        "note_cards": note_cards,
        "subjects": subjects,
        "current_term_name": current_term(),
        "has_subjects": bool(subjects),
        "has_nonterm_filters": bool(selected_subject or selected_lecture or search_query or scope != "all"),
        "lecture_options": lectures,
        "selected_subject": selected_subject,
        "selected_lecture": selected_lecture,
        "scope": scope,
        "search_query": search_query,
        "has_filters": bool(selected_subject or selected_lecture or search_query or scope != "all"),
        "filter_query": filter_query,
        "safe_next": request.get_full_path(),
        "active_page": "notes",
        "page_title": "Notes",
        "page_subtitle": "Your study notes",
        "nav_items": NAV_ITEMS,
    })


def _note_locks(request):
    subject_id = request.GET.get("subject")
    lecture_id = request.GET.get("lecture")
    locked_subject = get_object_or_404(current_term_subjects(request.user), pk=subject_id) if subject_id else None
    locked_lecture = None
    if lecture_id:
        locked_lecture = get_object_or_404(
            Lecture.objects.select_related("subject", "subject__course"),
            pk=lecture_id, subject__in=current_term_subjects(request.user),
        )
        if locked_subject and locked_lecture.subject_id != locked_subject.pk:
            raise Http404
        locked_subject = locked_lecture.subject
    return locked_subject, locked_lecture


def _note_form_response(request, form, *, next_url, locked_subject=None, locked_lecture=None, status=200):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    return render(request, "planner/_note_form.html" if is_ajax else "planner/note_form.html", {
        "form": form,
        "drawer": is_ajax,
        "form_action": request.get_full_path(),
        "next_url": next_url,
        "locked_subject": locked_subject,
        "locked_lecture": locked_lecture,
        "page_title": "Edit note" if form.instance.pk else "Add note",
        "active_page": "notes",
        "page_subtitle": "Save notes for a subject or lecture",
        "nav_items": NAV_ITEMS,
    }, status=status)


@login_required
def note_add(request):
    locked_subject, locked_lecture = _note_locks(request)
    next_url = _safe_next(request, default=reverse("notes"))
    if request.method == "POST":
        form = NoteForm(request.POST, user=request.user, locked_subject=locked_subject, locked_lecture=locked_lecture)
        if form.is_valid():
            note = form.save(commit=False)
            note.user = request.user
            note.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True})
            return redirect(next_url)
        return _note_form_response(
            request, form, next_url=next_url, locked_subject=locked_subject, locked_lecture=locked_lecture,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )
    form = NoteForm(user=request.user, locked_subject=locked_subject, locked_lecture=locked_lecture)
    return _note_form_response(request, form, next_url=next_url, locked_subject=locked_subject, locked_lecture=locked_lecture)


@login_required
def note_edit(request, note_id):
    note = get_object_or_404(Note.objects.select_related("subject", "subject__course", "lecture"), pk=note_id, user=request.user)
    next_url = _safe_next(request, default=reverse("notes"))
    if request.method == "GET" and request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return redirect(next_url)
    if request.method == "POST":
        form = NoteForm(request.POST, instance=note, user=request.user)
        if form.is_valid():
            if form.has_changed():
                form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                note = get_object_or_404(
                    Note.objects.select_related("subject", "subject__course", "lecture"),
                    pk=note.pk,
                    user=request.user,
                )
                lecture_label = ""
                if note.lecture_id:
                    lecture_start = note.lecture.start_time
                    lecture_label = f"{note.lecture.get_day_of_week_display()} · {lecture_start.hour:02d}:{lecture_start.minute:02d} · {note.lecture.get_kind_display()}"
                return JsonResponse({
                    "ok": True,
                    "id": note.pk,
                    "title": note.title,
                    "body": note.body,
                    "updated_at": note.updated_at.isoformat(),
                    "updated_label": date_format(timezone.localtime(note.updated_at), "M j, Y, P"),
                    "subject": {
                        "id": note.subject_id,
                        "name": note.subject.course.name,
                        "code": note.subject.course.code,
                        "term": note.subject.term,
                    },
                    "lecture": {
                        "id": note.lecture_id,
                        "label": lecture_label,
                    },
                })
            return redirect(next_url)
        return _note_form_response(request, form, next_url=next_url, status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200)
    form = NoteForm(instance=note, user=request.user)
    return _note_form_response(request, form, next_url=next_url)


@login_required
@require_POST
def note_delete(request, note_id):
    note = get_object_or_404(Note, pk=note_id, user=request.user)
    next_url = _safe_next(request, default=reverse("notes"))
    note.delete()
    return redirect(next_url)


@login_required
def schedule(request, tab="classes"):
    if tab != "classes" and tab not in EXAM_TABS:
        raise Http404("Unknown schedule tab")

    term = current_term()
    subjects = current_term_subjects(request.user)
    tabs = [{
        "key": "classes",
        "label": "Classes",
        "url": reverse("schedule"),
        "active": tab == "classes",
    }]
    for key, config in EXAM_TABS.items():
        tabs.append({
            "key": key,
            "label": config["label"],
            "url": reverse(f"schedule_{key}"),
            "count": exams_for_term(request.user, term, config["kind"]).count(),
            "active": tab == key,
        })

    context = {
        "tabs": tabs,
        "tab": tab,
        "add_label": "Add class" if tab == "classes" else "Add exam",
        "add_url": reverse("lecture_add") if tab == "classes" else reverse("exam_add"),
        "safe_next": reverse("schedule") if tab == "classes" else request.get_full_path(),
        "selected_term": term,
        "current_term_name": term,
        "subjects": subjects,
        "has_subjects": subjects.exists(),
        "active_page": "schedule",
        "page_title": "Schedule",
        "page_subtitle": "Your weekly class schedule" if tab == "classes" else "Your exam schedule",
        "nav_items": NAV_ITEMS,
    }

    if tab == "classes":
        grouped = group_by_day(visible_lectures_for_term(request.user, term).annotate(
            notes_count=Count("notes", filter=Q(notes__user=request.user, notes__subject__user=request.user)),
        ))
        context.update({
            "days": SCHEDULE_DAYS,
            "day_cards": [
                {"key": day, "label": DAY_LABELS[day], "lectures": grouped[day]}
                for day in SCHEDULE_DAYS
            ],
            "day_labels": DAY_LABELS,
            "lectures_by_day": grouped,
            "any_lectures": any(grouped.values()),
            "today": WEEKDAY_TO_DAY[timezone.localdate().weekday()],
        })
    else:
        config = EXAM_TABS[tab]
        exams = list(exams_for_term(request.user, term, config["kind"]))
        today = timezone.localdate()
        now = timezone.localtime().replace(year=today.year, month=today.month, day=today.day)
        exam_weeks = exam_calendar(exams, now)
        exam_days = []
        for week in exam_weeks:
            exam_days.extend(week["days"])
            for extra in week["weekend_extras"]:
                exam_days.append({
                    "header_label": extra["date_label"],
                    "aria_label": extra["aria_label"],
                    "is_today": extra["item"]["exam"].date == today,
                    "items": [extra["item"]],
                })
        context.update({
            "exam_tab": config,
            "exam_kind": config["kind"],
            "exam_weeks": exam_weeks,
            "exam_days": exam_days,
            "today": WEEKDAY_TO_DAY[today.weekday()] if today.weekday() in (6, 0, 1, 2, 3) else None,
            "today_date": today,
            "empty_message": config["empty_message"],
        })
    return render(request, "planner/schedule.html", context)


@login_required
def exam_add(request):
    kind = request.GET.get("kind", "")
    if kind not in dict(Exam.Kind.choices):
        kind = Exam.Kind.MIDTERM
    next_url = _safe_next(request, default=reverse("schedule"))

    if request.method == "POST":
        form = ExamForm(request.POST, user=request.user)
        if form.is_valid():
            form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True, "redirect": next_url})
            return redirect(next_url)
        return _exam_form_response(
            request, form, next_url=next_url, kind=kind,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )

    form = ExamForm(user=request.user, initial={"kind": kind})
    return _exam_form_response(request, form, next_url=next_url, kind=kind)


@login_required
def exam_edit(request, exam_id):
    exam = get_object_or_404(
        Exam.objects.select_related("subject", "subject__course"),
        pk=exam_id,
        subject__user=request.user,
    )
    next_url = _safe_next(request, default=reverse("schedule"))

    if request.method == "POST":
        form = ExamForm(request.POST, instance=exam, user=request.user)
        if form.is_valid():
            form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True, "redirect": next_url})
            return redirect(next_url)
        return _exam_form_response(
            request, form, next_url=next_url, kind=exam.kind,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )

    form = ExamForm(instance=exam, user=request.user)
    return _exam_form_response(request, form, next_url=next_url, kind=exam.kind)


@login_required
@require_POST
def exam_delete(request, exam_id):
    exam = get_object_or_404(Exam, pk=exam_id, subject__user=request.user)
    next_url = _safe_next(request)
    exam.delete()
    return redirect(next_url)


def _exam_form_response(request, form, *, next_url, kind=None, status=200):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    template = "planner/_exam_form.html" if is_ajax else "planner/exam_form.html"
    label = dict(Exam.Kind.choices).get(kind, "Exam")
    return render(request, template, {
        "form": form,
        "drawer": is_ajax,
        "form_action": request.get_full_path(),
        "next_url": next_url,
        "kind": kind,
        "page_title": f"Edit {label.lower()}" if form.instance.pk else f"Add {label.lower()}",
        "page_subtitle": "Update the exam details" if form.instance.pk else "Add an exam to your schedule",
        "active_page": "schedule",
        "nav_items": NAV_ITEMS,
    }, status=status)


@login_required
def assessments(request):
    user_subjects = current_term_subjects(request.user)

    status = request.GET.get("status", "all")
    if status not in {"all", "pending", "done"}:
        status = "all"
    assessment_type = request.GET.get("type", "all")
    if assessment_type not in {"all", "quiz", "assignment"}:
        assessment_type = "all"

    term_items = Assessment.objects.filter(subject__in=user_subjects)
    counts = {
        "all": term_items.count(),
        "pending": term_items.filter(status=Assessment.Status.PENDING).count(),
        "done": term_items.filter(status=Assessment.Status.DONE).count(),
    }
    pending_count = counts["pending"]

    subject_options = list(user_subjects.order_by("course__name"))
    requested_subject = request.GET.get("subject", "")
    subject_ids = {str(subject.pk) for subject in subject_options}
    selected_subject = requested_subject if requested_subject in subject_ids else ""

    filtered_items = term_items.select_related("subject", "subject__course")
    if status != "all":
        filtered_items = filtered_items.filter(status=status)
    if assessment_type != "all":
        filtered_items = filtered_items.filter(type=assessment_type)
    if selected_subject:
        filtered_items = filtered_items.filter(subject_id=selected_subject)

    pending_items = list(filtered_items.filter(status=Assessment.Status.PENDING).order_by("due_at", "pk"))
    done_items = list(filtered_items.filter(status=Assessment.Status.DONE).order_by("-due_at", "-pk"))
    items = pending_items + done_items

    filter_values = {"type": assessment_type, "subject": selected_subject}
    status_urls = {
        value: f"{reverse('assessments')}?{urlencode({'status': value, **filter_values})}"
        for value in ("all", "pending", "done")
    }
    no_subjects_in_term = not user_subjects.exists()
    safe_next = request.get_full_path()
    return render(request, "planner/assignments.html", {
        "items": items,
        "counts": counts,
        "pending_count": pending_count,
        "status": status,
        "status_urls": status_urls,
        "assessment_type": assessment_type,
        "selected_subject": selected_subject,
        "subject_options": subject_options,
        "current_term_name": current_term(),
        "no_subjects_in_term": no_subjects_in_term,
        "no_assessments_at_all": counts["all"] == 0 and user_subjects.exists(),
        "safe_next": safe_next,
        "active_page": "assignments",
        "page_title": "Quizzes & Assignments",
        "page_subtitle": "Track your coursework",
        "nav_items": NAV_ITEMS,
    })


def _assessment_form_response(request, form, *, next_url, locked_subject=None, status=200):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    template = "planner/_assessment_form.html" if is_ajax else "planner/assessment_form.html"
    return render(request, template, {
        "form": form,
        "drawer": is_ajax,
        "form_action": request.get_full_path(),
        "next_url": next_url,
        "locked_subject": locked_subject,
        "page_title": "Edit assessment" if form.instance.pk else "Add assessment",
        "page_subtitle": "Update the details" if form.instance.pk else "Add a quiz or assignment",
        "active_page": "assignments",
        "nav_items": NAV_ITEMS,
    }, status=status)


@login_required
def assessment_add(request):
    locked_subject = None
    subject_id = request.GET.get("subject")
    if subject_id:
        locked_subject = get_object_or_404(current_term_subjects(request.user), pk=subject_id)
    next_url = _safe_next(request, default=reverse("assessments"))

    if request.method == "POST":
        form = AssessmentForm(request.POST, user=request.user, locked_subject=locked_subject)
        if form.is_valid():
            form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True})
            return redirect(next_url)
        return _assessment_form_response(
            request, form, next_url=next_url, locked_subject=locked_subject,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )

    form = AssessmentForm(user=request.user, locked_subject=locked_subject)
    return _assessment_form_response(request, form, next_url=next_url, locked_subject=locked_subject)


@login_required
def assessment_edit(request, assessment_id):
    assessment = get_object_or_404(
        Assessment.objects.select_related("subject", "subject__course"),
        pk=assessment_id,
        subject__user=request.user,
    )
    next_url = _safe_next(request, default=reverse("assessments"))

    if request.method == "POST":
        form = AssessmentForm(request.POST, instance=assessment, user=request.user)
        if form.is_valid():
            form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True})
            return redirect(next_url)
        return _assessment_form_response(
            request, form, next_url=next_url,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )

    form = AssessmentForm(instance=assessment, user=request.user)
    return _assessment_form_response(request, form, next_url=next_url)


@login_required
@require_POST
def assessment_toggle(request, assessment_id):
    assessment = get_object_or_404(Assessment, pk=assessment_id, subject__user=request.user)
    assessment.status = (
        Assessment.Status.PENDING if assessment.is_done else Assessment.Status.DONE
    )
    assessment.save(update_fields=["status"])
    return redirect(_safe_next(request, default=reverse("assessments")))


@login_required
@require_POST
def assessment_delete(request, assessment_id):
    assessment = get_object_or_404(Assessment, pk=assessment_id, subject__user=request.user)
    next_url = _safe_next(request, default=reverse("assessments"))
    assessment.delete()
    return redirect(next_url)


def _gpa_url(mode="all", term=None, subject_ids=None):
    query = {"mode": mode}
    if term:
        query["term"] = term
    if subject_ids:
        query["subject"] = subject_ids
    return f"{reverse('gpa')}?{urlencode(query, doseq=True)}"


def _gpa_row(subject, selected=False):
    return {
        "subject": subject,
        "selected": selected,
        "counted": counts_in_gpa(subject.letter_grade) and subject.course.credits > 0,
        "points": points_for(subject.letter_grade),
        "credit_tenths": subject.course.credits * 10,
    }


@login_required
def gpa_page(request, start_form=None, force_mode=None):
    mode = force_mode or request.GET.get("mode", "term")
    if mode not in {"term", "all", "custom"}:
        mode = "term"

    user_subjects = Subject.objects.filter(user=request.user).select_related("course")
    user_terms = unique_terms(user_subjects.order_by().values_list("term", flat=True).distinct())
    term_options = unique_terms([*user_terms, current_term()])
    term_options.sort(key=lambda term: (not is_current_term(term), term_sort_key(term)))
    selected_term = request.GET.get("term", current_term())
    selected_term = canonical_term(selected_term)
    if not any(same_term(selected_term, term) for term in term_options):
        selected_term = current_term()
    term_option_items = [{"term": term, "selected": same_term(term, selected_term)} for term in term_options]

    all_subjects = list(user_subjects)
    all_subjects.sort(key=lambda subject: (
        term_sort_key(subject.term), subject.course.name.casefold(), subject.course.code.casefold(),
    ))
    selected_ids = set()
    for raw_id in request.GET.getlist("subject"):
        try:
            selected_ids.add(int(raw_id))
        except (TypeError, ValueError):
            continue
    custom_subjects = [subject for subject in all_subjects if subject.pk in selected_ids]

    if mode == "term":
        subjects = list(filter_term_queryset(user_subjects, selected_term).order_by("course__name", "course__code"))
        summary = gpa_summary((subject.letter_grade, subject.course.credits) for subject in subjects)
    elif mode == "all":
        subjects = all_subjects
        summary = gpa_summary((subject.letter_grade, subject.course.credits) for subject in subjects)
    else:
        subjects = custom_subjects
        summary = gpa_summary((subject.letter_grade, subject.course.credits) for subject in subjects)

    start_point = GPAStart.objects.filter(user=request.user).first()
    if mode == "all" and start_point:
        summary = with_starting_point(summary, start_point.credits, start_point.gpa)

    rows = [_gpa_row(subject, selected=subject.pk in selected_ids) for subject in subjects]
    subject_groups = []
    if mode == "custom":
        custom_by_term = {}
        for subject in all_subjects:
            custom_by_term.setdefault(canonical_term(subject.term), []).append(_gpa_row(subject, subject.pk in selected_ids))
        subject_groups = [
            {"term": term, "rows": custom_by_term[term]}
            for term in sorted(custom_by_term, key=term_sort_key)
        ]

    breakdown = by_term_breakdown(request.user) if mode == "all" else []
    snapshots = list(GPASnapshot.objects.filter(user=request.user).order_by("-created_at", "-pk")[:10]) if mode == "all" else []
    latest_snapshot = snapshots[0] if snapshots else None
    difference = None
    if latest_snapshot and summary["gpa"] is not None:
        difference = round_gpa(summary["gpa"]) - latest_snapshot.gpa

    if start_form is None:
        start_form = GPAStartForm(
            instance=start_point,
            initial={"credits": 0, "gpa": 0},
        )

    quality_points_display = summary["quality_points"].quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP,
    )
    context = {
        "mode": mode,
        "selected_term": selected_term,
        "term_options": term_options,
        "term_option_items": term_option_items,
        "rows": rows,
        "subject_groups": subject_groups,
        "selected_subject_ids": selected_ids,
        "has_subjects": bool(subjects) if mode != "custom" else bool(all_subjects),
        "all_subjects": all_subjects,
        "grade_choices": GRADE_CHOICES,
        "grade_points": {letter: str(points) for letter, points in POINTS.items()},
        "summary": summary,
        "gpa_display": f"{round_gpa(summary['gpa']):.2f}" if summary["gpa"] is not None else "-",
        "credits_display": f"{summary['credits']:.1f}",
        "quality_points_display": f"{quality_points_display:.2f}",
        "subject_count": summary["subject_count"],
        "has_counted_subjects": summary["subject_count"] > 0 or summary["credits"] > 0,
        "starting_point": start_point,
        "start_credits_tenths": int(start_point.credits * 10) if start_point else 0,
        "start_gpa_hundredths": int(start_point.gpa * 100) if start_point else 0,
        "start_form": start_form,
        "breakdown": breakdown,
        "snapshots": snapshots,
        "latest_snapshot": latest_snapshot,
        "snapshot_difference": difference,
        "snapshot_difference_display": f"{difference:+.2f}" if difference is not None else "",
        "page_title": "GPA Calculator",
        "page_subtitle": "Monitor your academic progress",
        "active_page": "gpa",
        "nav_items": NAV_ITEMS,
    }
    return render(request, "planner/gpa.html", context)


@login_required
@require_POST
def gpa_save_grades(request):
    mode = request.POST.get("mode", "term")
    if mode not in {"term", "all"}:
        mode = "term"
    term = request.POST.get("term", current_term())
    grade_values = {value for value, _ in GRADE_CHOICES}
    submitted = []
    for key in request.POST:
        if not key.startswith("grade_"):
            continue
        match = re.fullmatch(r"grade_(\d+)", key)
        if not match:
            return HttpResponseBadRequest("Invalid subject id.")
        letter = request.POST.get(key)
        if letter not in grade_values:
            return HttpResponseBadRequest("Choose a valid letter grade.")
        submitted.append((int(match.group(1)), letter))

    ids = {subject_id for subject_id, _ in submitted}
    subjects = {
        subject.pk: subject
        for subject in Subject.objects.filter(user=request.user, pk__in=ids)
    }
    if ids != set(subjects):
        raise Http404
    for subject_id, letter in submitted:
        subject = subjects[subject_id]
        subject.letter_grade = letter
        subject.grade_points = points_for(letter)
        subject.save(update_fields=["letter_grade", "grade_points"])

    messages.success(request, "Grades saved.")
    return redirect(_gpa_url(mode=mode, term=term))


@login_required
@require_POST
def gpa_start(request):
    start_point = GPAStart.objects.filter(user=request.user).first()
    if request.POST.get("action") == "clear":
        if start_point:
            start_point.delete()
        messages.success(request, "Starting point cleared.")
        return redirect(_gpa_url("all"))

    form = GPAStartForm(request.POST, instance=start_point)
    if not form.is_valid():
        return gpa_page(request, start_form=form, force_mode="all")
    start_point = form.save(commit=False)
    start_point.user = request.user
    start_point.save()
    messages.success(request, "Starting point saved.")
    return redirect(_gpa_url("all"))


@login_required
@require_POST
def gpa_save_snapshot(request):
    form = GPASnapshotForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest("Enter a valid snapshot label.")
    subjects = Subject.objects.filter(user=request.user).select_related("course")
    summary = gpa_summary((subject.letter_grade, subject.course.credits) for subject in subjects)
    start_point = GPAStart.objects.filter(user=request.user).first()
    if start_point:
        summary = with_starting_point(summary, start_point.credits, start_point.gpa)
    if summary["gpa"] is None:
        messages.error(request, "Add grades before saving a cumulative GPA.")
        return redirect(_gpa_url("all"))

    GPASnapshot.objects.create(
        user=request.user,
        label=form.cleaned_data["label"].strip(),
        gpa=round_gpa(summary["gpa"]),
        total_credits=summary["credits"].quantize(Decimal("0.1")),
        quality_points=summary["quality_points"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
    )
    messages.success(request, "Cumulative GPA saved.")
    return redirect(_gpa_url("all"))


@login_required
@require_POST
def gpa_snapshot_delete(request, snapshot_id):
    snapshot = get_object_or_404(GPASnapshot, pk=snapshot_id, user=request.user)
    snapshot.delete()
    messages.success(request, "Saved GPA deleted.")
    return redirect(_gpa_url("all"))


def signup(request):
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save(commit=False)
                user.save()
                UserProfile.objects.create(user=user, code=form.cleaned_data["code"])
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return redirect("dashboard")
    else:
        form = SignUpForm()
    return render(request, "registration/signup.html", {"form": form})


@login_required
def task_list(request):
    if request.method == "POST":
        action = request.POST.get("action")
        task_id = request.POST.get("task_id")
        if action == "add":
            title = request.POST.get("title", "").strip()
            if title:
                priority = request.POST.get("priority", "medium")
                if priority not in dict(Task.PRIORITY_CHOICES):
                    priority = "medium"
                due_at = parse_datetime(request.POST.get("due_at", ""))
                if due_at and timezone.is_naive(due_at):
                    due_at = timezone.make_aware(due_at)
                try:
                    remind_before = int(request.POST.get("remind_before_minutes", ""))
                except (TypeError, ValueError):
                    remind_before = None
                if remind_before not in dict(Task.REMINDER_CHOICES) or not due_at:
                    remind_before = None
                Task.objects.create(
                    user=request.user, title=title, priority=priority, due_at=due_at,
                    remind_before_minutes=remind_before,
                )
        elif action == "toggle":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            task.is_done = not task.is_done
            task.save(update_fields=["is_done"])
        elif action == "delete":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            task.delete()
        elif action == "delete_many":
            task_ids = [value for value in request.POST.getlist("task_ids") if value.isdecimal()]
            Task.objects.filter(user=request.user, id__in=task_ids).delete()
        return redirect("todo")

    user_tasks = Task.objects.filter(user=request.user)
    status = request.GET.get("status", "all")
    if status not in {"all", "pending", "done"}:
        status = "all"
    tasks = user_tasks.order_by("is_done", "due_at", "id")
    if status == "pending":
        tasks = tasks.filter(is_done=False)
    elif status == "done":
        tasks = tasks.filter(is_done=True)
    counts = {
        "all": user_tasks.count(),
        "pending": user_tasks.filter(is_done=False).count(),
        "done": user_tasks.filter(is_done=True).count(),
    }
    return render(request, "planner/todo.html", {
        "tasks": tasks, "counts": counts, "pending_count": counts["pending"], "status": status,
        "active_page": "todo", "page_title": "To-do list", "page_subtitle": "Small steps, steady progress.", "nav_items": NAV_ITEMS,
    })


@login_required
def task_edit(request, task_id):
    task = get_object_or_404(Task, id=task_id, user=request.user)
    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        priority = request.POST.get("priority", "medium")
        if priority not in dict(Task.PRIORITY_CHOICES):
            priority = "medium"
        due_at = parse_datetime(request.POST.get("due_at", ""))
        if due_at and timezone.is_naive(due_at):
            due_at = timezone.make_aware(due_at)
        try:
            remind_before = int(request.POST.get("remind_before_minutes", ""))
        except (TypeError, ValueError):
            remind_before = None
        if remind_before not in dict(Task.REMINDER_CHOICES) or not due_at:
            remind_before = None
        if title and priority in dict(Task.PRIORITY_CHOICES):
            task.title = title
            task.priority = priority
            task.due_at = due_at
            task.remind_before_minutes = remind_before
            task.save(update_fields=["title", "priority", "due_at", "remind_before_minutes"])
            return redirect("todo")
    return render(request, "planner/task_edit.html", {
        "task": task, "due_value": timezone.localtime(task.due_at).strftime("%Y-%m-%dT%H:%M") if task.due_at else "",
        "active_page": "todo", "page_title": "Edit task", "page_subtitle": "Update your task details", "nav_items": NAV_ITEMS,
    })


@login_required
def subjects(request):
    user_subjects = Subject.objects.filter(user=request.user).select_related("course")
    available_terms = unique_terms(user_subjects.order_by().values_list("term", flat=True))
    term_filter = request.GET.get("term", current_term()).strip()
    term_filter = "all" if term_filter.casefold() == "all" else canonical_term(term_filter)
    if term_filter != "all" and not any(same_term(term_filter, term) for term in [*available_terms, current_term()]):
        term_filter = current_term()
    search_query = request.GET.get("q", "").strip()
    filtered_subjects = filter_term_queryset(user_subjects, term_filter)
    if search_query:
        filtered_subjects = filtered_subjects.filter(
            Q(course__name__icontains=search_query) | Q(course__code__icontains=search_query)
        )
    filtered_subjects = filtered_subjects.order_by("term", "course__name")

    other_terms = [term for term in available_terms if not is_current_term(term)]
    other_terms.sort(key=term_sort_key, reverse=True)
    term_tabs = [{
        "term": term,
        "count": filter_term_queryset(user_subjects, term).count(),
        "active": term_filter != "all" and same_term(term_filter, term),
    } for term in other_terms]
    current_subject_count = filter_term_queryset(user_subjects, current_term()).count()
    return render(request, "planner/subjects.html", {
        "subjects": filtered_subjects,
        "total_count": user_subjects.count(),
        "total_credit_hours": total_subject_credit_hours(request.user),
        "term_tabs": term_tabs,
        "active_term": "" if term_filter == "all" else term_filter,
        "selected_term": term_filter,
        "current_term_name": current_term(),
        "current_subject_count": current_subject_count,
        "current_term_active": term_filter != "all" and is_current_term(term_filter),
        "search_query": search_query,
        "has_filters": bool(term_filter == "all" or (term_filter != "all" and not is_current_term(term_filter)) or search_query),
        "catalog_payload": build_catalog_payload(request.user),
        "active_page": "subjects",
        "page_title": "Subjects",
        "page_subtitle": "Everything for each course in one place.",
        "nav_items": NAV_ITEMS,
    })


@login_required
def subject_detail(request, subject_id):
    subject = get_object_or_404(Subject.objects.select_related("course"), id=subject_id, user=request.user)
    placements = subject.course.program_placements.all()
    subject_assessments = Assessment.objects.filter(
        subject=subject,
        subject__user=request.user,
        status=Assessment.Status.PENDING,
    ).select_related("subject", "subject__course").order_by("due_at", "pk")[:5]
    lectures_by_day = group_by_day(Lecture.objects.filter(
        subject=subject,
        subject__user=request.user,
        day_of_week__in=SCHEDULE_DAYS,
    ).select_related("subject", "subject__course").annotate(
        notes_count=Count("notes", filter=Q(notes__user=request.user, notes__subject__user=request.user)),
    ))
    subject_notes = list(Note.objects.filter(
        user=request.user, subject=subject, subject__user=request.user,
    ).select_related("lecture").order_by("-updated_at", "-pk")[:5])
    lecture_days = [
        {"key": day, "label": DAY_LABELS[day], "lectures": lectures_by_day[day]}
        for day in DAY_ORDER
    ]
    return render(request, "planner/subject_detail.html", {
        "subject": subject,
        "can_add_items": is_current_term(subject.term),
        "placements": placements,
        "lecture_days": lecture_days,
        "has_lectures": any(lectures_by_day.values()),
        "subject_assessments": subject_assessments,
        "subject_notes": subject_notes,
        "subject_note_count": Note.objects.filter(user=request.user, subject=subject).count(),
        "day_labels": DAY_LABELS,
        "lectures_by_day": lectures_by_day,
        "safe_next": request.get_full_path(),
        "active_page": "subjects",
        "page_title": subject.name,
        "page_subtitle": subject.term,
        "nav_items": NAV_ITEMS,
    })


def _safe_next(request, default=None):
    candidate = request.POST.get("next") or request.GET.get("next")
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return default or reverse("schedule")


def _lecture_form_response(request, form, *, term, next_url, locked_subject=None, status=200):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    template = "planner/_lecture_form.html" if is_ajax else "planner/lecture_form.html"
    selected_kind = (form.data.get("kind") if form.is_bound else None) or form.instance.kind
    class_type_label = dict(Lecture.KIND_CHOICES).get(selected_kind, form.instance.get_kind_display())
    action = "Edit" if form.instance.pk else "Add"
    context = {
        "form": form,
        "drawer": is_ajax,
        "form_action": request.get_full_path(),
        "term": term,
        "next_url": next_url,
        "locked_subject": locked_subject,
        "warning": bool(form.conflicts and not form.cleaned_data.get("confirm_overlap")),
        "active_page": "schedule",
        "class_type_label": class_type_label,
        "page_title": f"{action} {class_type_label.lower()}",
        "page_subtitle": "Update lecture details" if form.instance.pk else "Add a class to your schedule",
        "nav_items": NAV_ITEMS,
    }
    return render(request, template, context, status=status)


@login_required
def lecture_add(request):
    locked_subject = None
    locked_subject_id = request.GET.get("subject")
    if locked_subject_id:
        locked_subject = get_object_or_404(current_term_subjects(request.user), pk=locked_subject_id)
    term = current_term()
    next_url = _safe_next(request, default=reverse("schedule"))
    if request.method == "POST":
        form = LectureForm(
            request.POST, user=request.user, term=term, locked_subject=locked_subject,
        )
        if form.is_valid():
            if form.conflicts and not form.cleaned_data.get("confirm_overlap"):
                return _lecture_form_response(
                    request, form, term=term, next_url=next_url,
                    locked_subject=locked_subject,
                )
            form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True, "redirect": next_url})
            return redirect(next_url)
        return _lecture_form_response(
            request, form, term=term, next_url=next_url,
            locked_subject=locked_subject,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )

    form = LectureForm(user=request.user, term=term, locked_subject=locked_subject)
    return _lecture_form_response(request, form, term=term, next_url=next_url, locked_subject=locked_subject)


@login_required
def lecture_edit(request, lecture_id):
    lecture = get_object_or_404(
        Lecture.objects.select_related("subject", "subject__course"),
        pk=lecture_id,
        subject__user=request.user,
    )
    term = lecture.subject.term
    next_url = _safe_next(request, default=reverse("schedule"))
    if request.method == "POST":
        form = LectureForm(request.POST, instance=lecture, user=request.user, term=term)
        if form.is_valid():
            if form.conflicts and not form.cleaned_data.get("confirm_overlap"):
                return _lecture_form_response(request, form, term=term, next_url=next_url)
            form.save()
            if request.headers.get("X-Requested-With") == "XMLHttpRequest":
                return JsonResponse({"ok": True, "redirect": next_url})
            return redirect(next_url)
        return _lecture_form_response(
            request, form, term=term, next_url=next_url,
            status=422 if request.headers.get("X-Requested-With") == "XMLHttpRequest" else 200,
        )

    form = LectureForm(instance=lecture, user=request.user, term=term)
    return _lecture_form_response(request, form, term=term, next_url=next_url)


@login_required
@require_POST
def lecture_delete(request, lecture_id):
    lecture = get_object_or_404(Lecture, pk=lecture_id, subject__user=request.user)
    next_url = _safe_next(request)
    lecture.delete()
    return redirect(next_url)


@login_required
def subject_edit(request, subject_id):
    subject = get_object_or_404(Subject.objects.select_related("course"), id=subject_id, user=request.user)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if request.method == "POST":
        form = SubjectForm(request.POST, instance=subject, user=request.user)
        if form.is_valid():
            form.save()
            if is_ajax:
                return JsonResponse({"ok": True})
            return redirect("subjects")
        if is_ajax:
            return render(request, "planner/_subject_edit_form.html", {
                "subject": subject,
                "form": form,
                "drawer": True,
            }, status=422)
    else:
        form = SubjectForm(instance=subject, user=request.user)
        if is_ajax:
            return render(request, "planner/_subject_edit_form.html", {
                "subject": subject,
                "form": form,
                "drawer": True,
            })
    return render(request, "planner/subject_edit.html", {
        "subject": subject,
        "form": form,
        "active_page": "subjects",
        "page_title": "Edit subject",
        "page_subtitle": subject.name,
        "nav_items": NAV_ITEMS,
    })


@login_required
@require_POST
def subject_add(request):
    try:
        payload = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": "Send valid JSON."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "The request must be a JSON object."}, status=400)
    term = canonical_term(payload.get("term"))
    items = payload.get("items")
    if not any(same_term(term, choice) for choice in term_choices()):
        return JsonResponse({"error": "Choose a valid term."}, status=400)
    if not isinstance(items, list) or not 1 <= len(items) <= 30:
        return JsonResponse({"error": "Choose between 1 and 30 courses."}, status=400)

    requested_items = []
    seen_ids = set()
    for item in items:
        if not isinstance(item, dict):
            return JsonResponse({"error": "Each course must be an object."}, status=400)
        course_id = item.get("course_id")
        if isinstance(course_id, bool) or not isinstance(course_id, int) or course_id < 1:
            return JsonResponse({"error": "Each course needs a valid course id."}, status=400)
        if course_id in seen_ids:
            continue
        instructor = item.get("instructor", "")
        if not isinstance(instructor, str):
            return JsonResponse({"error": "Doctor name must be text."}, status=400)
        instructor = instructor.strip()
        if len(instructor) > 100:
            return JsonResponse({"error": "Doctor name must be 100 characters or fewer."}, status=400)
        seen_ids.add(course_id)
        requested_items.append((course_id, instructor))

    course_map = Course.objects.in_bulk(seen_ids)
    unknown_ids = seen_ids - course_map.keys()
    if unknown_ids:
        return JsonResponse({"error": "One or more courses were not found."}, status=400)

    skipped = []
    created = 0
    with transaction.atomic():
        already_added = set(filter_term_queryset(
            Subject.objects.filter(user=request.user, course_id__in=seen_ids), term,
        ).values_list("course_id", flat=True))
        for course_id, instructor in requested_items:
            if course_id in already_added:
                skipped.append({"course_id": course_id, "reason": "already added"})
                continue
            Subject.objects.create(
                user=request.user,
                course=course_map[course_id],
                term=term,
                instructor=instructor,
            )
            created += 1

    messages.success(request, f"{created} subjects added to {term}")
    return JsonResponse({"ok": True, "created": created, "skipped": skipped, "term": term})


@login_required
@require_POST
def subject_delete(request, subject_id):
    subject = get_object_or_404(Subject, id=subject_id, user=request.user)
    subject.delete()
    return redirect("subjects")

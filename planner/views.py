import json

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .forms import SignUpForm, SubjectForm
from .models import Subject, Task
from .catalog import build_catalog_payload
from .models import Course
from .terms import term_choices

NAV_ITEMS = [
    ("dashboard", "Dashboard", "fa-house", "dashboard"),
    ("subjects", "Subjects", "fa-book-open", "subjects"),
    ("schedule", "Schedule", "fa-calendar-days", "schedule"),
    ("assignments", "Quizzes & Assignments", "fa-file-lines", "assignments"),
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
    "notes": ("Notes", "Your study notes"),
    "settings": ("Settings", "Manage your preferences"),
}


@login_required
def dashboard(request):
    tasks = Task.objects.filter(user=request.user, is_done=False).order_by("due_at", "id")[:3]
    return render(request, "planner/dashboard.html", {"pending_tasks": tasks, "active_page": "dashboard", "page_title": "Dashboard", "page_subtitle": "Fall 2026", "nav_items": NAV_ITEMS})


@login_required
def page(request, page_name):
    title, subtitle = PAGE_DETAILS[page_name]
    return render(request, f"planner/{page_name}.html", {"active_page": page_name, "page_title": title, "page_subtitle": subtitle, "nav_items": NAV_ITEMS})


def signup(request):
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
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
                Task.objects.create(user=request.user, title=title, priority=priority, due_at=due_at)
        elif action == "toggle":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            task.is_done = not task.is_done
            task.save(update_fields=["is_done"])
        elif action == "delete":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            task.delete()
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
        if title and priority in dict(Task.PRIORITY_CHOICES):
            task.title = title
            task.priority = priority
            task.due_at = due_at
            task.save(update_fields=["title", "priority", "due_at"])
            return redirect("todo")
    return render(request, "planner/task_edit.html", {
        "task": task, "due_value": timezone.localtime(task.due_at).strftime("%Y-%m-%dT%H:%M") if task.due_at else "",
        "active_page": "todo", "page_title": "Edit task", "page_subtitle": "Update your task details", "nav_items": NAV_ITEMS,
    })


@login_required
def subjects(request):
    user_subjects = Subject.objects.filter(user=request.user).select_related("course")
    available_terms = list(user_subjects.order_by().values_list("term", flat=True).distinct())
    available_terms.sort()
    term_filter = request.GET.get("term", "").strip()
    search_query = request.GET.get("q", "").strip()
    filtered_subjects = user_subjects
    if term_filter:
        filtered_subjects = filtered_subjects.filter(term=term_filter)
    if search_query:
        filtered_subjects = filtered_subjects.filter(
            Q(course__name__icontains=search_query) | Q(course__code__icontains=search_query)
        )
    filtered_subjects = filtered_subjects.order_by("term", "course__name")

    term_tabs = [{"term": term, "count": user_subjects.filter(term=term).count()} for term in available_terms]
    return render(request, "planner/subjects.html", {
        "subjects": filtered_subjects,
        "total_count": user_subjects.count(),
        "term_tabs": term_tabs,
        "active_term": term_filter,
        "search_query": search_query,
        "has_filters": bool(term_filter or search_query),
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
    return render(request, "planner/subject_detail.html", {
        "subject": subject,
        "placements": placements,
        "active_page": "subjects",
        "page_title": subject.name,
        "page_subtitle": subject.term,
        "nav_items": NAV_ITEMS,
    })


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
    term = payload.get("term")
    items = payload.get("items")
    if term not in term_choices():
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
        already_added = set(Subject.objects.filter(
            user=request.user,
            term=term,
            course_id__in=seen_ids,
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

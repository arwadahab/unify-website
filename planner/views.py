from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_datetime

from .forms import SignUpForm
from .models import Task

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
                Task.objects.create(user=request.user, title=title, priority=priority, due_at=due_at)
        elif action == "toggle":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            task.is_done = not task.is_done
            task.save(update_fields=["is_done"])
        elif action == "edit":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            title = request.POST.get("title", "").strip()
            if title:
                task.title = title
                task.save(update_fields=["title"])
        elif action == "delete":
            task = get_object_or_404(Task, id=task_id, user=request.user)
            task.delete()
        return redirect("todo")

    tasks = Task.objects.filter(user=request.user).order_by("is_done", "due_at", "id")
    return render(request, "planner/todo.html", {"tasks": tasks, "active_page": "todo", "page_title": "To-do", "page_subtitle": "Keep track of your tasks", "nav_items": NAV_ITEMS})

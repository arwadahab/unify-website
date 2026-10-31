from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from .models import Task


@login_required
def task_list(request):
    if request.method == "POST":
        title = request.POST.get("title", "").strip()
        if title:
            Task.objects.create(title=title)
        return redirect("task_list")

    tasks = Task.objects.all()
    return render(request, "planner/tasks.html", {"tasks": tasks})

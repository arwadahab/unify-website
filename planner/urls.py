from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("todo/", views.task_list, name="todo"),
    path("subjects/", views.page, {"page_name": "subjects"}, name="subjects"),
    path("schedule/", views.page, {"page_name": "schedule"}, name="schedule"),
    path("assignments/", views.page, {"page_name": "assignments"}, name="assignments"),
    path("gpa/", views.page, {"page_name": "gpa"}, name="gpa"),
    path("notes/", views.page, {"page_name": "notes"}, name="notes"),
    path("settings/", views.page, {"page_name": "settings"}, name="settings"),
    path("signup/", views.signup, name="signup"),
]

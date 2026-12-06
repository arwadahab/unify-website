from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("todo/", views.task_list, name="todo"),
    path("todo/<int:task_id>/edit/", views.task_edit, name="task_edit"),
    path("subjects/", views.subjects, name="subjects"),
    path("subjects/add/", views.subject_add, name="subject_add"),
    path("subjects/<int:subject_id>/", views.subject_detail, name="subject_detail"),
    path("subjects/<int:subject_id>/edit/", views.subject_edit, name="subject_edit"),
    path("subjects/<int:subject_id>/delete/", views.subject_delete, name="subject_delete"),
    path("schedule/", views.page, {"page_name": "schedule"}, name="schedule"),
    path("assignments/", views.page, {"page_name": "assignments"}, name="assignments"),
    path("gpa/", views.page, {"page_name": "gpa"}, name="gpa"),
    path("notes/", views.page, {"page_name": "notes"}, name="notes"),
    path("settings/", views.page, {"page_name": "settings"}, name="settings"),
    path("signup/", views.signup, name="signup"),
]

from django.urls import path
from django.contrib.auth.views import PasswordChangeDoneView, PasswordChangeView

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
    path("schedule/", views.schedule, name="schedule"),
    path("schedule/lectures/add/", views.lecture_add, name="lecture_add"),
    path("schedule/lectures/<int:lecture_id>/edit/", views.lecture_edit, name="lecture_edit"),
    path("schedule/lectures/<int:lecture_id>/delete/", views.lecture_delete, name="lecture_delete"),
    path("assignments/", views.assessments, name="assessments"),
    path("assignments/", views.assessments, name="assignments"),
    path("assignments/add/", views.assessment_add, name="assessment_add"),
    path("assignments/<int:assessment_id>/edit/", views.assessment_edit, name="assessment_edit"),
    path("assignments/<int:assessment_id>/toggle/", views.assessment_toggle, name="assessment_toggle"),
    path("assignments/<int:assessment_id>/delete/", views.assessment_delete, name="assessment_delete"),
    path("gpa/", views.gpa_page, name="gpa"),
    path("gpa/save-grades/", views.gpa_save_grades, name="gpa_save_grades"),
    path("gpa/start/", views.gpa_start, name="gpa_start"),
    path("gpa/snapshots/save/", views.gpa_save_snapshot, name="gpa_save_snapshot"),
    path("gpa/snapshots/<int:snapshot_id>/delete/", views.gpa_snapshot_delete, name="gpa_snapshot_delete"),
    path("notes/", views.notes_list, name="notes"),
    path("notes/add/", views.note_add, name="note_add"),
    path("notes/<int:note_id>/edit/", views.note_edit, name="note_edit"),
    path("notes/<int:note_id>/delete/", views.note_delete, name="note_delete"),
    path("settings/", views.settings_page, name="settings"),
    path("settings/password/", PasswordChangeView.as_view(template_name="registration/password_change_form.html"), name="password_change"),
    path("settings/password/done/", PasswordChangeDoneView.as_view(template_name="registration/password_change_done.html"), name="password_change_done"),
    path("settings/export/", views.export_my_data, name="export_my_data"),
    path("signup/", views.signup, name="signup"),
]

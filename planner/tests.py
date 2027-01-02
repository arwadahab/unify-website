import csv
import json
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.template import Template, Context
from django.utils import timezone
from django.urls import reverse

from .forms import AssessmentForm, ExamForm, LectureForm, NoteForm, ProfileForm, SignUpForm, SubjectForm
from .context_processors import sidebar_term
from .grades import letter_for_percent
from .catalog import build_catalog_payload
from .models import Assessment, Course, Exam, GPAStart, GPASnapshot, Lecture, Note, ProgramCourse, Subject, Task, UserProfile
from .assessment_utils import due_date_label, overdue_assessments, upcoming_assessments
from .exams import exam_badges, exams_for_term
from .export_utils import build_user_export
from . import greetings
from .gpa_utils import by_term_breakdown, cumulative_summary, gpa_summary, retaken_ids, round_gpa, subjects_summary, with_starting_point
from .schedule_utils import DAY_ORDER, SCHEDULE_DAYS, find_conflicts, group_by_day, today_lectures
from .terms import canonical_term, current_term, is_current_term, same_term, term_choices, term_sort_key, total_subject_credit_hours
from .dashboard_utils import time_left_label
from .reminder_utils import due_reminders, next_lecture_start

# Tests that freeze the clock in the past must not log the user out: the dashboard
# saves the session, and its expiry is counted from the frozen time.
LONG_SESSION = 60 * 60 * 24 * 365 * 50


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SettingsTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="settings-user", email="me@example.com", password="test-pass-123")
        self.other_user = get_user_model().objects.create_user(username="other-settings", email="other@example.com", password="test-pass-123")
        self.settings_url = reverse("settings")

    def make_subject(self, user, code="SET101"):
        course = Course.objects.create(code=code, name=f"Course {code}", credits=3)
        return Subject.objects.create(user=user, course=course, term="Fall 2027", letter_grade="A", grade_points=Decimal("4.00"))

    def test_login_required_for_settings_password_export_and_delete(self):
        for url in (self.settings_url, reverse("password_change"), reverse("export_my_data")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertRedirects(response, f"{reverse('login')}?next={url}")
        response = self.client.post(self.settings_url, {"form_action": "delete"})
        self.assertRedirects(response, f"{reverse('login')}?next={self.settings_url}")
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_profile_update_saves_name_and_adds_code_without_changing_email(self):
        self.client.force_login(self.user)
        editable_page = self.client.get(self.settings_url)
        self.assertContains(editable_page, 'id="id_code"')
        self.assertFalse(editable_page.context["profile_form"].fields["code"].disabled)
        self.assertNotContains(editable_page, 'name="email"')
        response = self.client.post(self.settings_url, {
            "form_action": "profile", "first_name": "Ada", "last_name": "Lovelace", "code": " ada-101 ",
        })
        self.assertRedirects(response, self.settings_url)
        self.user.refresh_from_db()
        self.assertEqual((self.user.first_name, self.user.last_name, self.user.email), ("Ada", "Lovelace", "me@example.com"))
        self.assertEqual(self.user.profile.code, "ADA-101")
        locked_page = self.client.get(self.settings_url)
        self.assertContains(locked_page, 'id="id_code"')
        self.assertTrue(locked_page.context["profile_form"].fields["code"].disabled)

    def test_profile_rejects_another_users_code_and_locks_saved_code(self):
        UserProfile.objects.create(user=self.other_user, code="OTHER-101")
        form = ProfileForm({"first_name": "", "last_name": "", "code": " other-101 "}, instance=self.user)
        self.assertFalse(form.is_valid())
        self.assertIn("code", form.errors)

        UserProfile.objects.create(user=self.user, code="SET-101")
        locked_form = ProfileForm({"first_name": "Updated", "last_name": "Name", "code": "OTHER-101"}, instance=self.user)
        self.assertTrue(locked_form.fields["code"].disabled)
        self.assertTrue(locked_form.is_valid(), locked_form.errors)
        locked_form.save()
        self.user.refresh_from_db()
        self.assertEqual(self.user.profile.code, "SET-101")

    def test_signup_rejects_duplicate_code_and_username_code_collisions(self):
        UserProfile.objects.create(user=self.other_user, code="OTHER-101")
        payload = {
            "first_name": "Third", "last_name": "Student", "username": "third",
            "code": " other-101 ", "password1": "StrongPass123!", "password2": "StrongPass123!",
        }
        duplicate = SignUpForm(payload)
        self.assertFalse(duplicate.is_valid())
        self.assertIn("code", duplicate.errors)

        payload["code"] = "OTHER-SETTINGS"
        username_collision = SignUpForm(payload)
        self.assertFalse(username_collision.is_valid())
        self.assertIn("code", username_collision.errors)

        payload["code"] = "NEW-101"
        payload["username"] = "other-101"
        code_collision = SignUpForm(payload)
        self.assertFalse(code_collision.is_valid())
        self.assertIn("username", code_collision.errors)

    def test_password_change_correct_and_wrong_old_password(self):
        self.client.force_login(self.user)
        bad = self.client.post(reverse("password_change"), {
            "old_password": "wrong", "new_password1": "NewStrongPass123!", "new_password2": "NewStrongPass123!",
        })
        self.assertEqual(bad.status_code, 200)
        self.assertTrue(self.user.check_password("test-pass-123"))
        good = self.client.post(reverse("password_change"), {
            "old_password": "test-pass-123", "new_password1": "NewStrongPass123!", "new_password2": "NewStrongPass123!",
        })
        self.assertRedirects(good, reverse("password_change_done"))
        self.assertTrue(self.client.session.get("_auth_user_id"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("NewStrongPass123!"))

    def test_export_is_attachment_and_contains_only_own_data_without_password(self):
        self.client.force_login(self.user)
        own_subject = self.make_subject(self.user)
        self.make_subject(self.other_user, "OTH101")
        own_lecture = Lecture.objects.create(subject=own_subject, day_of_week="mon", start_time=time(9), end_time=time(10))
        Lecture.objects.create(subject=Subject.objects.get(user=self.other_user), day_of_week="tue", start_time=time(9), end_time=time(10))
        own_assessment = Assessment.objects.create(subject=own_subject, title="My assessment", type="quiz", due_at=timezone.now() + timedelta(days=1))
        Assessment.objects.create(subject=Subject.objects.get(user=self.other_user), title="Other assessment", type="quiz", due_at=timezone.now())
        Task.objects.create(user=self.user, title="My task")
        Task.objects.create(user=self.other_user, title="Other task")
        GPAStart.objects.create(user=self.user, credits=12, gpa=Decimal("3.50"))
        GPASnapshot.objects.create(user=self.user, label="My snapshot", gpa=Decimal("3.50"), total_credits=12, quality_points=42)
        Note.objects.create(user=self.user, subject=own_subject, lecture=own_lecture, title="My note", body="Private note")
        response = self.client.get(reverse("export_my_data"))
        data = json.loads(response.content)
        self.assertEqual(response["Content-Type"], "application/json; charset=utf-8")
        self.assertIn("attachment; filename=\"unify-export-settings-user.json\"", response["Content-Disposition"])
        self.assertEqual(data["profile"]["username"], self.user.username)
        self.assertNotIn("password", data["profile"])
        self.assertEqual([entry["course_code"] for entry in data["subjects"]], [own_subject.course.code])
        self.assertEqual([entry["title"] for entry in data["tasks"]], ["My task"])
        self.assertEqual([entry["title"] for entry in data["assessments"]], [own_assessment.title])
        self.assertEqual(len(data["lectures"]), 1)
        self.assertEqual(data["gpa_start"]["gpa"], "3.50")
        self.assertEqual(len(data["gpa_snapshots"]), 1)
        self.assertEqual(data["notes"][0]["body"], "Private note")
        self.assertNotIn("other-settings", response.content.decode())
        self.assertNotIn(self.user.password, response.content.decode())

    def test_overview_counts_are_own_user_scoped(self):
        own_subject = self.make_subject(self.user)
        other_subject = self.make_subject(self.other_user, "OTH102")
        Lecture.objects.create(subject=own_subject, day_of_week="mon", start_time=time(9), end_time=time(10))
        Lecture.objects.create(subject=other_subject, day_of_week="tue", start_time=time(9), end_time=time(10))
        Assessment.objects.create(subject=own_subject, title="Pending", type="quiz", due_at=timezone.now() + timedelta(days=1))
        done = Assessment.objects.create(subject=own_subject, title="Done", type="assignment", due_at=timezone.now() + timedelta(days=2), status=Assessment.Status.DONE)
        Assessment.objects.create(subject=other_subject, title="Private", type="quiz", due_at=timezone.now())
        Task.objects.create(user=self.user, title="Task")
        Task.objects.create(user=self.other_user, title="Other task")
        Note.objects.create(user=self.user, subject=own_subject, body="Own note")
        Note.objects.create(user=self.other_user, subject=other_subject, body="Other note")
        self.client.force_login(self.user)
        response = self.client.get(self.settings_url)
        counts = response.context["account_counts"]
        self.assertEqual((counts["subjects"], counts["lectures"], counts["assessments_pending"], counts["assessments_done"], counts["tasks"], counts["notes"]), (1, 1, 1, 1, 1, 1))
        self.assertEqual(done.status, Assessment.Status.DONE)

    def test_delete_wrong_password_and_get_do_not_delete(self):
        self.client.force_login(self.user)
        self.make_subject(self.user)
        response = self.client.get(self.settings_url)
        self.assertEqual(response.status_code, 200)
        response = self.client.post(self.settings_url, {"form_action": "delete", "password": "wrong", "confirm": "on"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "password you entered is incorrect")
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_delete_confirmed_account_removes_own_data_and_keeps_other_user(self):
        self.client.force_login(self.user)
        own_subject = self.make_subject(self.user)
        self.make_subject(self.other_user, "OTH103")
        Task.objects.create(user=self.user, title="Delete me")
        Task.objects.create(user=self.other_user, title="Keep me")
        Note.objects.create(user=self.user, subject=own_subject, body="Delete note")
        response = self.client.post(self.settings_url, {"form_action": "delete", "password": "test-pass-123", "confirm": "on"})
        self.assertRedirects(response, reverse("login"))
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertTrue(get_user_model().objects.filter(pk=self.other_user.pk).exists())
        self.assertFalse(Task.objects.filter(user_id=self.user.pk).exists())
        self.assertTrue(Task.objects.filter(user=self.other_user, title="Keep me").exists())
        self.assertFalse(Subject.objects.filter(user_id=self.user.pk).exists())

    def test_staff_and_superuser_deletion_is_blocked(self):
        for elevated_user in (
            get_user_model().objects.create_user(username="staff-user", password="test-pass-123", is_staff=True),
            get_user_model().objects.create_superuser(username="root-user", email="root@example.com", password="test-pass-123"),
        ):
            with self.subTest(user=elevated_user.username):
                self.client.force_login(elevated_user)
                response = self.client.post(self.settings_url, {"form_action": "delete", "password": "test-pass-123", "confirm": "on"})
                self.assertContains(response, "cannot be deleted from this page")
                self.assertTrue(get_user_model().objects.filter(pk=elevated_user.pk).exists())


@override_settings(CURRENT_TERM="Fall 2027")
class SettingsCreditHoursTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="credit-owner", password="pass123")
        self.other_user = user_model.objects.create_user(username="credit-other", password="pass123")
        self.client.force_login(self.user)

    def make_subject(self, user, code, term, credits):
        course = Course.objects.create(code=code, name=f"Course {code}", credits=credits)
        return Subject.objects.create(user=user, course=course, term=term)

    def test_settings_counts_all_terms_matches_subjects_badge_and_excludes_other_users(self):
        self.make_subject(self.user, "UP101", "Fall 2027", 3)
        self.make_subject(self.user, "LOW101", "fall 2027", 4)
        self.make_subject(self.user, "OLD101", "Spring 2026", 2)
        self.make_subject(self.other_user, "PRIV1", "Fall 2027", 12)

        settings_response = self.client.get(reverse("settings"), {"term": "Fall 2027", "q": "no-match"})
        subjects_response = self.client.get(reverse("subjects"), {"term": "all", "q": "no-match"})

        self.assertEqual(settings_response.context["account_counts"]["subjects"], 3)
        self.assertEqual(settings_response.context["total_credit_hours"], 9)
        self.assertEqual(subjects_response.context["total_count"], 3)
        self.assertEqual(subjects_response.context["total_credit_hours"], 9)
        self.assertContains(settings_response, "<dt>Credit hours</dt><dd>9</dd>")
        self.assertNotContains(settings_response, "9.0")
        self.assertEqual(settings_response.context["account_counts"]["lectures"], 0)

    def test_settings_shows_zero_subjects_and_credit_hours_for_empty_user(self):
        response = self.client.get(reverse("settings"))

        self.assertEqual(response.context["account_counts"]["subjects"], 0)
        self.assertEqual(response.context["total_credit_hours"], 0)
        self.assertContains(response, "<dt>Credit hours</dt><dd>0</dd>")


@override_settings(CURRENT_TERM="Fall 2027", PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AccountCodeFlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="code-student", email="private@example.com", password="StrongPass123!",
            first_name="Code", last_name="Student",
        )
        self.other_user = get_user_model().objects.create_user(
            username="other-code-student", email="other@example.com", password="StrongPass123!",
        )

    def signup_payload(self, **updates):
        payload = {
            "first_name": "New", "last_name": "Student", "code": " abc-123 ",
            "username": "new-student", "password1": "StrongPass123!", "password2": "StrongPass123!",
        }
        payload.update(updates)
        return payload

    def test_signup_creates_profile_and_logs_in_without_email(self):
        signup_page = self.client.get(reverse("signup"))
        self.assertContains(signup_page, 'autocomplete="new-password"')
        self.assertNotContains(signup_page, 'name="email"')
        response = self.client.post(reverse("signup"), self.signup_payload())

        self.assertRedirects(response, reverse("dashboard"))
        user = get_user_model().objects.get(username="new-student")
        self.assertEqual((user.first_name, user.last_name, user.email), ("New", "Student", ""))
        self.assertEqual(user.profile.code, "ABC-123")
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_signup_requires_names_and_valid_code_format(self):
        for field, value in (("first_name", ""), ("last_name", ""), ("code", "AB"), ("code", "A" * 33), ("code", "AB C"), ("code", "A.BC")):
            with self.subTest(field=field, value=value):
                form = SignUpForm(self.signup_payload(**{field: value}))
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)
        self.assertNotIn("email", SignUpForm().fields)

    def test_login_accepts_username_or_code_and_uses_generic_errors(self):
        UserProfile.objects.create(user=self.user, code="STU-101")
        login_url = reverse("login")
        login_page = self.client.get(login_url)
        self.assertContains(login_page, "Username or code")
        self.assertContains(login_page, 'autocomplete="username"')

        by_username = self.client.post(login_url, {"username": "CODE-STUDENT", "password": "StrongPass123!"})
        self.assertRedirects(by_username, reverse("dashboard"))
        self.client.logout()
        by_code = self.client.post(login_url, {"username": " stu-101 ", "password": "StrongPass123!"})
        self.assertRedirects(by_code, reverse("dashboard"))
        self.client.logout()

        wrong_password = self.client.post(login_url, {"username": "STU-101", "password": "wrong"})
        unknown_user = self.client.post(login_url, {"username": "UNKNOWN-101", "password": "wrong"})
        generic_error = "Your username or password was not accepted. Please try again."
        self.assertContains(wrong_password, generic_error)
        self.assertContains(unknown_user, generic_error)

    def test_login_without_profile_and_model_backend_admin_login_still_work(self):
        self.assertTrue(self.client.login(username=self.user.username, password="StrongPass123!"))
        settings_page = self.client.get(reverse("settings"))
        dashboard_page = self.client.get(reverse("dashboard"))
        self.assertEqual(settings_page.status_code, 200)
        self.assertEqual(dashboard_page.status_code, 200)
        self.assertNotContains(settings_page, "private@example.com")
        self.assertNotContains(dashboard_page, "private@example.com")
        self.assertNotContains(dashboard_page, 'class="top-code"')

        admin_user = get_user_model().objects.create_superuser(
            username="admin-code-test", email="admin@example.com", password="AdminPass123!",
        )
        self.client.logout()
        self.assertTrue(self.client.login(username=admin_user.username, password="AdminPass123!"))

    def test_topbar_and_settings_show_code_without_email(self):
        UserProfile.objects.create(user=self.user, code="STU-101")
        self.client.force_login(self.user)

        dashboard_page = self.client.get(reverse("dashboard"))
        settings_page = self.client.get(reverse("settings"))
        self.assertContains(dashboard_page, '<div class="top-code">STU-101</div>')
        self.assertNotContains(dashboard_page, "private@example.com")
        self.assertNotContains(settings_page, "private@example.com")
        self.assertNotContains(settings_page, 'name="email"')
        self.assertContains(settings_page, 'id="id_code"')
        self.assertContains(settings_page, "disabled")
        self.assertContains(settings_page, "readonly")

    def test_signup_rejects_both_directions_of_username_code_collision(self):
        UserProfile.objects.create(user=self.other_user, code="TAKEN-101")

        code_used_as_username = SignUpForm(self.signup_payload(code="other-code-student"))
        self.assertFalse(code_used_as_username.is_valid())
        self.assertIn("code", code_used_as_username.errors)

        username_used_as_code = SignUpForm(self.signup_payload(username="taken-101"))
        self.assertFalse(username_used_as_code.is_valid())
        self.assertIn("username", username_used_as_code.errors)

    def test_inactive_user_cannot_authenticate_by_code(self):
        UserProfile.objects.create(user=self.user, code="STU-101")
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        response = self.client.post(reverse("login"), {"username": "STU-101", "password": "StrongPass123!"})

        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TaskViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="first", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="second", password="test-pass-123")
        self.todo_url = reverse("todo")

    def test_logged_out_user_is_redirected_to_login(self):
        response = self.client.get(self.todo_url)

        self.assertRedirects(response, f"{reverse('login')}?next={self.todo_url}")

    def test_adds_task_without_valid_due_date(self):
        self.client.force_login(self.user)

        response = self.client.post(self.todo_url, {
            "action": "add",
            "title": "Read chapter",
            "priority": "high",
        })

        self.assertRedirects(response, self.todo_url)
        self.client.post(self.todo_url, {
            "action": "add",
            "title": "Invalid date",
            "priority": "low",
            "due_at": "not-a-date",
        })

        tasks = list(Task.objects.order_by("id"))
        self.assertEqual(len(tasks), 2)
        self.assertEqual(tasks[0].user, self.user)
        self.assertEqual(tasks[0].title, "Read chapter")
        self.assertEqual(tasks[0].priority, "high")
        self.assertIsNone(tasks[0].due_at)
        self.assertEqual(tasks[1].title, "Invalid date")
        self.assertIsNone(tasks[1].due_at)

    def test_adds_task_with_due_date(self):
        self.client.force_login(self.user)

        self.client.post(self.todo_url, {
            "action": "add",
            "title": "Submit report",
            "priority": "medium",
            "due_at": "2030-01-02T03:04",
        })

        task = Task.objects.get()
        self.assertIsNotNone(task.due_at)
        self.assertEqual(timezone.localtime(task.due_at).strftime("%Y-%m-%d %H:%M"), "2030-01-02 03:04")

    def test_invalid_priority_falls_back_to_medium(self):
        self.client.force_login(self.user)

        self.client.post(self.todo_url, {
            "action": "add",
            "title": "Review notes",
            "priority": "urgent",
        })

        self.assertEqual(Task.objects.get().priority, "medium")

    def test_empty_or_whitespace_title_creates_nothing(self):
        self.client.force_login(self.user)

        for title in ("", "   \t\n"):
            with self.subTest(title=repr(title)):
                self.client.post(self.todo_url, {
                    "action": "add",
                    "title": title,
                    "priority": "low",
                })

        self.assertEqual(Task.objects.count(), 0)

    def test_toggle_marks_task_done_and_pending(self):
        self.client.force_login(self.user)
        task = Task.objects.create(user=self.user, title="Toggle me")

        self.client.post(self.todo_url, {"action": "toggle", "task_id": task.id})
        task.refresh_from_db()
        self.assertTrue(task.is_done)

        self.client.post(self.todo_url, {"action": "toggle", "task_id": task.id})
        task.refresh_from_db()
        self.assertFalse(task.is_done)

    def test_delete_removes_task(self):
        self.client.force_login(self.user)
        task = Task.objects.create(user=self.user, title="Delete me")

        self.client.post(self.todo_url, {"action": "delete", "task_id": task.id})

        self.assertFalse(Task.objects.filter(id=task.id).exists())

    def test_other_user_cannot_access_or_change_tasks(self):
        task = Task.objects.create(user=self.user, title="Private task", priority="low")
        self.client.force_login(self.other_user)

        list_response = self.client.get(self.todo_url)
        self.assertNotContains(list_response, "Private task")

        toggle_response = self.client.post(self.todo_url, {
            "action": "toggle", "task_id": task.id,
        })
        delete_response = self.client.post(self.todo_url, {
            "action": "delete", "task_id": task.id,
        })
        edit_url = reverse("task_edit", args=[task.id])
        edit_get_response = self.client.get(edit_url)
        edit_post_response = self.client.post(edit_url, {
            "title": "Changed by another user", "priority": "high",
        })

        self.assertEqual(toggle_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertEqual(edit_get_response.status_code, 404)
        self.assertEqual(edit_post_response.status_code, 404)
        task.refresh_from_db()
        self.assertEqual(task.user, self.user)
        self.assertEqual(task.title, "Private task")
        self.assertEqual(task.priority, "low")
        self.assertFalse(task.is_done)
        self.assertTrue(Task.objects.filter(id=task.id).exists())

    def test_edit_updates_title_and_priority(self):
        self.client.force_login(self.user)
        task = Task.objects.create(user=self.user, title="Old title", priority="low")

        response = self.client.post(reverse("task_edit", args=[task.id]), {
            "title": "New title",
            "priority": "high",
        })

        self.assertRedirects(response, self.todo_url)
        task.refresh_from_db()
        self.assertEqual(task.title, "New title")
        self.assertEqual(task.priority, "high")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2026")
class SubjectViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="subject-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="subject-other", password="test-pass-123")
        self.course = Course.objects.create(code="MATH201", name="Calculus", credits=3)
        self.subject = Subject.objects.create(
            user=self.user, course=self.course, term="Fall 2026", instructor="Dr. Rivera",
        )

    def test_subject_list_is_login_required_and_only_shows_current_users_subjects(self):
        other_course = Course.objects.create(code="ENG101", name="English", credits=2)
        Subject.objects.create(user=self.other_user, course=other_course, term="Fall 2026")

        response = self.client.get(reverse("subjects"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('subjects')}")

        self.client.force_login(self.user)
        response = self.client.get(reverse("subjects"))
        self.assertContains(response, "Calculus")
        self.assertEqual(list(response.context["subjects"].values_list("course__name", flat=True)), ["Calculus"])

    def test_other_user_cannot_view_edit_or_delete_subject(self):
        self.client.force_login(self.other_user)

        detail_response = self.client.get(reverse("subject_detail", args=[self.subject.id]))
        edit_response = self.client.get(reverse("subject_edit", args=[self.subject.id]))
        delete_response = self.client.post(reverse("subject_delete", args=[self.subject.id]))

        self.assertEqual(detail_response.status_code, 404)
        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.user, self.user)

    def test_subject_detail_shows_catalog_and_study_plan_details(self):
        ProgramCourse.objects.create(
            course=self.course,
            department="CMPN",
            term_order=3,
            term_name="Semester 3",
            semester_no=3,
            level="Level One",
            elective_slot="",
            kind="required",
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("subject_detail", args=[self.subject.id]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Calculus")
        self.assertContains(response, "Computer · Semester 3 · Level One")
        self.assertContains(response, "No grade yet")

    def test_term_filter_and_search_work_together(self):
        physics = Course.objects.create(code="PHYS102", name="Physics", credits=4)
        other = Course.objects.create(code="MATH202", name="Advanced Calculus", credits=3)
        Subject.objects.create(user=self.user, course=physics, term="Fall 2026")
        Subject.objects.create(user=self.user, course=other, term="Spring 2026")
        self.client.force_login(self.user)

        response = self.client.get(reverse("subjects"), {"term": "Fall 2026", "q": "MATH"})
        self.assertEqual(
            list(response.context["subjects"].values_list("course__name", flat=True)),
            ["Calculus"],
        )

    def test_subject_form_derives_grade_points_from_letter_and_ignores_posted_value(self):
        form = SubjectForm(
            data={"term": "Fall 2026", "instructor": "", "letter_grade": "A-", "grade_points": "0.25"},
            instance=self.subject,
            user=self.user,
        )

        self.assertTrue(form.is_valid(), form.errors)
        subject = form.save()
        subject.refresh_from_db()
        self.assertEqual(subject.grade_points, Decimal("3.70"))

    def test_pass_withdrawal_and_empty_grade_have_no_points(self):
        for letter in ("P", "W", ""):
            with self.subTest(letter=letter):
                form = SubjectForm(
                    data={"term": "Fall 2026", "instructor": "", "letter_grade": letter,
                          "grade_points": "4.00"},
                    instance=self.subject,
                    user=self.user,
                )
                self.assertTrue(form.is_valid(), form.errors)
                self.assertIsNone(form.cleaned_data["grade_points"])

    def test_grades_percentage_boundaries(self):
        self.assertEqual(letter_for_percent(97), "A+")
        self.assertEqual(letter_for_percent("96.99"), "A")
        self.assertEqual(letter_for_percent(60), "D")
        self.assertEqual(letter_for_percent("59.99"), "F")

    def test_subject_edit_form_rejects_duplicate_course_in_same_term(self):
        Subject.objects.create(user=self.user, course=self.course, term="Spring 2027")
        form = SubjectForm(
            data={"term": "Spring 2027", "instructor": "", "letter_grade": "", "grade_points": ""},
            instance=self.subject,
            user=self.user,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("You already have this course in Spring 2027", form.errors["term"])

    def test_database_rejects_duplicate_user_course_term(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Subject.objects.create(user=self.user, course=self.course, term="Fall 2026")

    def test_subject_edit_updates_term_instructor_and_grade(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("subject_edit", args=[self.subject.id]), {
            "term": "Spring 2027",
            "instructor": "Dr. Chen",
            "letter_grade": "A-",
            "grade_points": "3.70",
        })

        self.assertRedirects(response, reverse("subjects"))
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.term, "Spring 2027")
        self.assertEqual(self.subject.instructor, "Dr. Chen")
        self.assertEqual(self.subject.letter_grade, "A-")
        self.assertEqual(str(self.subject.grade_points), "3.70")

    def test_subject_edit_allows_same_term_when_only_instructor_changes(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("subject_edit", args=[self.subject.id]), {
            "term": "Fall 2026",
            "instructor": "Dr. New Name",
            "letter_grade": "",
            "grade_points": "",
        })

        self.assertRedirects(response, reverse("subjects"))
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.term, "Fall 2026")
        self.assertEqual(self.subject.instructor, "Dr. New Name")

    def test_delete_requires_post_and_removes_only_owned_subject(self):
        self.client.force_login(self.user)
        delete_url = reverse("subject_delete", args=[self.subject.id])

        self.assertEqual(self.client.get(delete_url).status_code, 405)
        response = self.client.post(delete_url)

        self.assertRedirects(response, reverse("subjects"))
        self.assertFalse(Subject.objects.filter(id=self.subject.id).exists())

    def test_catalog_payload_is_scoped_and_keeps_all_course_placements(self):
        ProgramCourse.objects.create(
            course=self.course, department="CMPN", term_order=3,
            term_name="Semester 3", semester_no=3, level="Level One",
            elective_slot="", kind="required",
        )
        ProgramCourse.objects.create(
            course=self.course, department="ELCN", term_order=5,
            term_name="Semester 5", semester_no=5, level="Level Two",
            elective_slot="Elective 1", kind="elective",
        )
        Subject.objects.create(user=self.other_user, course=self.course, term="Spring 2026")

        payload = build_catalog_payload(self.user)
        course = next(row for row in payload["courses"] if row["id"] == self.course.id)

        self.assertEqual(len(course["placements"]), 2)
        self.assertEqual(payload["enrolled_by_term"]["Fall 2026"], [self.course.id])
        self.assertNotIn("Spring 2026", payload["enrolled_by_term"])

    def test_add_subject_endpoint_creates_only_for_current_user_and_skips_duplicates(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("subject_add"),
            data=json.dumps({"term": "Spring 2027", "items": [
                {"course_id": self.course.id, "instructor": "Dr. Lin"},
                {"course_id": self.course.id, "instructor": "Ignored"},
            ]}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "ok": True, "created": 1, "skipped": [], "term": "Spring 2027",
        })
        added = Subject.objects.get(user=self.user, term="Spring 2027", course=self.course)
        self.assertEqual(added.instructor, "Dr. Lin")
        self.assertFalse(Subject.objects.filter(user=self.other_user).exists())

    def test_add_subject_endpoint_skips_existing_term_enrollment(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("subject_add"),
            data=json.dumps({"term": "Fall 2026", "items": [
                {"course_id": self.course.id, "instructor": ""},
            ]}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["created"], 0)
        self.assertEqual(response.json()["skipped"], [{"course_id": self.course.id, "reason": "already added"}])
        self.assertEqual(Subject.objects.filter(user=self.user, term="Fall 2026").count(), 1)

    def test_add_subject_endpoint_rejects_invalid_payloads(self):
        self.client.force_login(self.user)
        cases = [
            {"term": "Unknown", "items": [{"course_id": self.course.id}]},
            {"term": "Fall 2026", "items": []},
            {"term": "Fall 2026", "items": [{"course_id": 999999}]},
            {"term": "Fall 2026", "items": [{"course_id": self.course.id, "instructor": "x" * 101}]},
            {"term": "Fall 2026", "items": [{"course_id": self.course.id}] * 31},
        ]
        for payload in cases:
            with self.subTest(payload=str(payload)[:80]):
                response = self.client.post(
                    reverse("subject_add"), data=json.dumps(payload), content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
        self.assertEqual(Subject.objects.filter(user=self.user).count(), 1)

    def test_ajax_edit_returns_partial_and_validates_with_422(self):
        self.client.force_login(self.user)
        url = reverse("subject_edit", args=[self.subject.id])
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}

        get_response = self.client.get(url, **headers)
        self.assertEqual(get_response.status_code, 200)
        self.assertContains(get_response, 'class="subject-edit-card drawer-edit-card"')

        update_response = self.client.post(url, {
            "term": "Fall 2026", "instructor": "Dr. Rivera", "letter_grade": "A-",
            "grade_points": "4.5",
        }, **headers)
        self.assertEqual(update_response.status_code, 200)
        self.assertJSONEqual(update_response.content, {"ok": True})
        self.subject.refresh_from_db()
        self.assertEqual(str(self.subject.grade_points), "3.70")

        self.client.force_login(self.other_user)
        other_response = self.client.get(url, **headers)
        self.assertEqual(other_response.status_code, 404)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2026")
class LectureScheduleTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="lecture-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="lecture-other", password="test-pass-123")
        self.course = Course.objects.create(code="PHYS101", name="Physics", credits=3)
        self.other_course = Course.objects.create(code="MATH301", name="Calculus II", credits=4)
        self.subject = Subject.objects.create(user=self.user, course=self.course, term="Fall 2026")
        self.other_term_subject = Subject.objects.create(
            user=self.user, course=self.other_course, term="Spring 2027",
        )
        self.other_subject = Subject.objects.create(
            user=self.other_user, course=self.course, term="Fall 2026",
        )
        self.client.force_login(self.user)

    def make_lecture(self, subject=None, day="sun", start="10:00", end="11:00", room=""):
        return Lecture.objects.create(
            subject=subject or self.subject,
            day_of_week=day,
            start_time=start,
            end_time=end,
            room=room,
        )

    def test_database_constraint_rejects_end_at_or_before_start(self):
        for end in ("10:00", "09:59"):
            with self.subTest(end=end):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        self.make_lecture(start="10:00", end=end)

    def test_form_shows_end_time_validation_message(self):
        form = LectureForm(
            data={
                "term": "Fall 2026", "subject": self.subject.pk, "day_of_week": "sun",
                "start_time": "10:00", "end_time": "10:00", "room": "",
                "remind_before_minutes": "",
            },
            user=self.user,
            term="Fall 2026",
        )

        self.assertFalse(form.is_valid())
        self.assertIn("End time must be after the start time", form.errors["end_time"])

    def test_cannot_add_to_another_users_subject_or_access_their_lecture(self):
        other_lecture = self.make_lecture(subject=self.other_subject)

        response = self.client.post(reverse("lecture_add"), {
            "term": "Fall 2026", "subject": self.other_subject.pk, "day_of_week": "mon",
            "start_time": "09:00", "end_time": "10:00", "room": "",
            "remind_before_minutes": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("subject", response.context["form"].errors)
        self.assertEqual(Lecture.objects.count(), 1)

        self.assertEqual(self.client.get(reverse("lecture_edit", args=[other_lecture.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("lecture_edit", args=[other_lecture.pk]), {}).status_code, 404)
        self.assertEqual(self.client.post(reverse("lecture_delete", args=[other_lecture.pk])).status_code, 404)

    def test_schedule_filters_by_selected_term_and_user(self):
        fall_lecture = self.make_lecture()
        spring_lecture = self.make_lecture(
            subject=self.other_term_subject, day="mon", start="12:00", end="13:00",
        )
        other_user_lecture = self.make_lecture(subject=self.other_subject, day="tue")

        response = self.client.get(reverse("schedule"), {"term": "Fall 2026"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Physics")
        self.assertNotContains(response, "Calculus II")
        self.assertEqual(list(response.context["lectures_by_day"]["sun"]), [fall_lecture])
        self.assertNotIn(spring_lecture, response.context["lectures_by_day"]["mon"])
        self.assertNotIn(other_user_lecture, response.context["lectures_by_day"]["tue"])

    def test_group_by_day_uses_day_order_and_sorts_each_day(self):
        late = self.make_lecture(start="12:00", end="13:00")
        early = self.make_lecture(start="08:00", end="09:00")
        monday = self.make_lecture(day="mon", start="09:00", end="10:00")

        grouped = group_by_day([late, monday, early])

        self.assertEqual(list(grouped), DAY_ORDER)
        self.assertEqual(grouped["sun"], [early, late])
        self.assertEqual(grouped["mon"], [monday])

    def test_find_conflicts_handles_overlap_touching_exclusion_and_scope(self):
        overlapping = self.make_lecture(start="10:00", end="11:00")
        touching = self.make_lecture(start="11:00", end="12:00")
        self.make_lecture(subject=self.other_term_subject, start="10:15", end="10:45")
        self.make_lecture(subject=self.other_subject, start="10:15", end="10:45")

        self.assertEqual(
            list(find_conflicts(self.user, "Fall 2026", "sun", "10:30", "11:00")),
            [overlapping],
        )
        self.assertEqual(
            list(find_conflicts(self.user, "Fall 2026", "sun", "10:00", "11:00", exclude_id=overlapping.pk)),
            [],
        )
        self.assertEqual(
            list(find_conflicts(self.user, "Fall 2026", "sun", "12:00", "13:00")),
            [],
        )
        self.assertNotIn(touching, find_conflicts(self.user, "Fall 2026", "sun", "10:00", "11:00"))

    def test_today_lectures_uses_sample_date_weekday_and_sorts_by_time(self):
        early = self.make_lecture(day="mon", start="08:00", end="09:00")
        late = self.make_lecture(day="mon", start="10:00", end="11:00")
        self.make_lecture(day="tue", start="07:00", end="08:00")

        result = list(today_lectures(self.user, date=date(2026, 12, 7), term="Fall 2026"))

        self.assertEqual(result, [early, late])

    def test_overlap_warning_can_be_confirmed_and_saved(self):
        self.make_lecture(start="10:00", end="11:00")
        post_data = {
            "term": "Fall 2026", "subject": self.subject.pk, "day_of_week": "sun",
            "start_time": "10:30", "end_time": "11:30", "room": "B-12",
            "remind_before_minutes": "",
        }

        warning_response = self.client.post(reverse("lecture_add"), post_data)

        self.assertEqual(warning_response.status_code, 200)
        self.assertContains(warning_response, "This class overlaps with:")
        self.assertContains(warning_response, "Physics, Sunday 10:00 - 11:00")
        self.assertEqual(Lecture.objects.count(), 1)

        post_data["confirm_overlap"] = "1"
        saved_response = self.client.post(reverse("lecture_add"), post_data)

        self.assertRedirects(saved_response, reverse("schedule"))
        self.assertEqual(Lecture.objects.count(), 2)

    def test_ajax_partial_and_invalid_form_status(self):
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        get_response = self.client.get(reverse("lecture_add") + "?term=Fall%202026", **headers)
        self.assertEqual(get_response.status_code, 200)
        self.assertContains(get_response, "data-ajax-lecture-form")
        self.assertContains(get_response, 'action="/schedule/lectures/add/?term=Fall%202026"')

        saved_response = self.client.post(reverse("lecture_add") + "?term=Fall%202026", {
            "term": "Fall 2026", "subject": self.subject.pk, "day_of_week": "thu",
            "start_time": "12:00", "end_time": "13:00", "room": "",
            "remind_before_minutes": "",
        }, **headers)
        self.assertEqual(saved_response.status_code, 200)
        self.assertJSONEqual(saved_response.content, {
            "ok": True,
            "redirect": reverse("schedule"),
        })

        invalid_response = self.client.post(reverse("lecture_add") + "?term=Fall%202026", {
            "term": "Fall 2026", "subject": self.subject.pk, "day_of_week": "sun",
            "start_time": "12:00", "end_time": "11:00", "room": "",
            "remind_before_minutes": "",
        }, **headers)
        self.assertEqual(invalid_response.status_code, 422)
        self.assertContains(invalid_response, "End time must be after the start time", status_code=422)

    def test_external_next_is_rejected(self):
        response = self.client.post(reverse("lecture_add"), {
            "term": "Fall 2026", "subject": self.subject.pk, "day_of_week": "wed",
            "start_time": "09:00", "end_time": "10:00", "room": "",
            "remind_before_minutes": "", "next": "https://example.com/",
        })

        self.assertRedirects(response, reverse("schedule"))

    def test_deleting_subject_cascades_to_lectures(self):
        lecture = self.make_lecture()
        response = self.client.post(reverse("subject_delete", args=[self.subject.pk]))

        self.assertRedirects(response, reverse("subjects"))
        self.assertFalse(Lecture.objects.filter(pk=lecture.pk).exists())


class CatalogLoaderTests(TestCase):
    def write_catalog(self, directory, rows):
        path = Path(directory) / "catalog.csv"
        fieldnames = [
            "department", "term_order", "term_name", "semester_no", "level",
            "elective_slot", "kind", "code", "name", "credits",
        ]
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_loader_is_idempotent_and_reports_counts(self):
        rows = [
            {"department": "ELCN", "term_order": "1", "term_name": "Semester 1", "semester_no": "1", "level": "Level One", "elective_slot": "", "kind": "required", "code": "CMPN010", "name": "Program Design", "credits": "4"},
            {"department": "CMPN", "term_order": "2", "term_name": "Semester 2", "semester_no": "2", "level": "Level One", "elective_slot": "", "kind": "required", "code": "CMPN010", "name": "Program Design", "credits": "4"},
        ]
        with TemporaryDirectory() as directory:
            path = self.write_catalog(directory, rows)
            first_output = StringIO()
            call_command("load_catalog", path=str(path), stdout=first_output)
            second_output = StringIO()
            call_command("load_catalog", path=str(path), stdout=second_output)

        self.assertIn("Courses: 1 created, 0 updated, 0 unchanged", first_output.getvalue())
        self.assertIn("Program rows: 2 created, 0 updated, 0 unchanged", first_output.getvalue())
        self.assertIn("Courses: 0 created, 0 updated, 1 unchanged", second_output.getvalue())
        self.assertIn("Program rows: 0 created, 0 updated, 2 unchanged", second_output.getvalue())
        self.assertEqual(Course.objects.count(), 1)
        self.assertEqual(Course.objects.get().program_placements.count(), 2)

    def test_loader_rejects_conflicting_credit_values(self):
        rows = [
            {"department": "ELCN", "term_order": "1", "term_name": "Semester 1", "semester_no": "1", "level": "Level One", "elective_slot": "", "kind": "required", "code": "GENN351", "name": "Course title", "credits": "3"},
            {"department": "CMPN", "term_order": "2", "term_name": "Semester 2", "semester_no": "2", "level": "Level One", "elective_slot": "", "kind": "required", "code": "GENN351", "name": "Course title", "credits": "4"},
        ]
        with TemporaryDirectory() as directory:
            path = self.write_catalog(directory, rows)
            with self.assertRaisesMessage(CommandError, "conflicting credit values"):
                call_command("load_catalog", path=str(path))

        self.assertEqual(Course.objects.count(), 0)


class CourseAndTermTests(TestCase):
    def test_same_code_can_have_different_names(self):
        first = Course.objects.create(code="GENN351", name="Different title one", credits=3)
        second = Course.objects.create(code="GENN351", name="Different title two", credits=4)

        self.assertNotEqual(first.id, second.id)
        self.assertEqual(Course.objects.filter(code="GENN351").count(), 2)

    def test_initials_follow_the_requested_word_rules(self):
        examples = [
            ("Physics", "PH"),
            ("Information Systems", "IS"),
            ("History of Engineering and Technology", "HE"),
        ]
        for index, (name, expected) in enumerate(examples):
            with self.subTest(name=name):
                course = Course.objects.create(code=f"TEST{index}", name=name, credits=1)
                subject = Subject.objects.create(
                    user=get_user_model().objects.create_user(username=f"initials-{index}"),
                    course=course,
                    term="Fall 2026",
                )
                self.assertEqual(subject.initials, expected)

    def test_accent_is_stable_for_the_same_course_code(self):
        user = get_user_model().objects.create_user(username="accent-user")
        first_course = Course.objects.create(code="SAME101", name="First name", credits=1)
        second_course = Course.objects.create(code="SAME101", name="Second name", credits=1)
        first = Subject.objects.create(user=user, course=first_course, term="Fall 2026")
        second = Subject.objects.create(user=user, course=second_course, term="Spring 2026")

        self.assertEqual(first.accent, second.accent)
        self.assertIn(first.accent, {f"accent-{number}" for number in range(1, 6)})

    def test_term_choices_include_current_term_and_current_term_uses_settings(self):
        self.assertEqual(len(term_choices()), 9)
        self.assertIn("Fall 2027", term_choices())
        self.assertEqual(len({term.casefold() for term in term_choices()}), len(term_choices()))
        for configured_term in ("Fall 2025", "Spring 2026", "Summer 2026", "Fall 2026"):
            with self.subTest(configured_term=configured_term), override_settings(CURRENT_TERM=configured_term):
                self.assertEqual(current_term(), configured_term)
                self.assertIn(configured_term, term_choices())
                self.assertEqual(len(term_choices()), 9)
        with override_settings(CURRENT_TERM="Winter 2029"):
            self.assertEqual(current_term(), "Winter 2029")
            self.assertIn("Winter 2029", term_choices())


class TermNormalizationTests(TestCase):
    def test_helpers_canonicalize_known_terms_and_compare_whitespace_insensitively(self):
        self.assertEqual(canonical_term("  fall   2027 "), "Fall 2027")
        self.assertEqual(canonical_term("  winter   term "), "winter term")
        self.assertTrue(same_term("fall 2027", " Fall   2027 "))
        self.assertFalse(same_term("Fall 2027", "Fall 2026"))
        with override_settings(CURRENT_TERM=" fall 2027 "):
            self.assertEqual(current_term(), "Fall 2027")
            self.assertTrue(is_current_term("FALL 2027"))

    def test_term_choices_have_no_case_duplicates_and_sort_case_insensitively(self):
        with override_settings(CURRENT_TERM="fall 2027"):
            choices = term_choices()
        self.assertEqual(len({choice.casefold() for choice in choices}), len(choices))
        self.assertEqual(choices.count("Fall 2027"), 1)
        self.assertEqual(term_sort_key("fall 2027"), term_sort_key("Fall 2027"))


@override_settings(
    CURRENT_TERM="fall 2027",
    SEMESTER_START=date(2026, 9, 20),
    SEMESTER_WEEKS=17,
)
class SidebarTermTests(TestCase):
    def get_sidebar_term(self, today):
        with patch("planner.context_processors.timezone.localdate", return_value=today):
            return sidebar_term(None)["sidebar_term"]

    def test_week_number_on_first_day_and_day_eight(self):
        start = date(2026, 9, 20)

        first_day = self.get_sidebar_term(start)
        day_eight = self.get_sidebar_term(start + timedelta(days=7))

        self.assertEqual((first_day["week"], first_day["percent"]), (1, 6))
        self.assertEqual(first_day["label"], "Week 1 of 17")
        self.assertEqual((day_eight["week"], day_eight["percent"]), (2, 12))
        self.assertEqual(day_eight["label"], "Week 2 of 17")

    def test_last_week(self):
        last_week = self.get_sidebar_term(date(2026, 9, 20) + timedelta(days=16 * 7))

        self.assertEqual(last_week["week"], 17)
        self.assertEqual(last_week["weeks"], 17)
        self.assertEqual(last_week["percent"], 100)
        self.assertEqual(last_week["label"], "Week 17 of 17")

    def test_before_start(self):
        result = self.get_sidebar_term(date(2026, 9, 17))

        self.assertEqual(result["week"], 0)
        self.assertEqual(result["percent"], 0)
        self.assertEqual(result["label"], "Starts in 3 days")

    def test_after_end(self):
        after_end = self.get_sidebar_term(date(2026, 9, 20) + timedelta(days=17 * 7))

        self.assertEqual(after_end["week"], 17)
        self.assertEqual(after_end["percent"], 100)
        self.assertEqual(after_end["label"], "Term ended")

    def test_logged_in_user_sees_dynamic_term_and_week_in_sidebar(self):
        user = get_user_model().objects.create_user(username="sidebar-user", password="test-pass-123")
        self.client.force_login(user)

        with patch(
            "planner.context_processors.timezone.localdate",
            return_value=date(2026, 9, 27),
        ):
            response = self.client.get(reverse("dashboard"))

        self.assertContains(response, "fall 2027")
        self.assertContains(response, "Week 2 of 17")


class GPAUtilityTests(TestCase):
    def test_gpa_summary_counts_f_but_skips_non_gpa_and_zero_credit_entries(self):
        summary = gpa_summary([
            ("A", 3), ("P", 3), ("W", 4), ("", 2), ("F", 2), ("A", 0),
        ])

        self.assertEqual(summary["quality_points"], Decimal("12.0"))
        self.assertEqual(summary["credits"], Decimal("5"))
        self.assertEqual(summary["gpa"], Decimal("2.4"))
        self.assertEqual(summary["subject_count"], 2)

    def test_round_gpa_uses_half_up_at_half_cent_boundaries(self):
        self.assertEqual(round_gpa("3.455"), Decimal("3.46"))
        self.assertEqual(round_gpa("3.445"), Decimal("3.45"))

    def test_starting_point_combines_previous_quality_points_and_credits(self):
        result = with_starting_point(
            gpa_summary([("A", 3)]),
            previous_credits=Decimal("30.0"),
            previous_gpa=Decimal("3.00"),
        )

        self.assertEqual(result["quality_points"], Decimal("102.0"))
        self.assertEqual(result["credits"], Decimal("33.0"))
        self.assertEqual(result["gpa"], Decimal("102") / Decimal("33"))

    def test_term_sort_key_orders_seasons_and_years(self):
        terms = ["Fall 2026", "Spring 2027", "Summer 2026", "Spring 2026"]

        self.assertEqual(sorted(terms, key=term_sort_key), [
            "Spring 2026", "Summer 2026", "Fall 2026", "Spring 2027",
        ])

    def test_by_term_breakdown_has_chronological_running_cumulative_gpa(self):
        user = get_user_model().objects.create_user(username="breakdown-user")
        first_course = Course.objects.create(code="GPA101", name="First", credits=3)
        second_course = Course.objects.create(code="GPA201", name="Second", credits=4)
        Subject.objects.create(user=user, course=first_course, term="Fall 2025", letter_grade="A")
        Subject.objects.create(user=user, course=second_course, term="Spring 2026", letter_grade="B")
        GPAStart.objects.create(user=user, credits=Decimal("3.0"), gpa=Decimal("3.00"))

        result = by_term_breakdown(user)

        self.assertEqual([item["term"] for item in result], ["Fall 2025", "Spring 2026"])
        self.assertEqual(result[0]["credits"], Decimal("3"))
        self.assertEqual(result[0]["term_gpa"], Decimal("4"))
        self.assertEqual(result[0]["running_gpa"], Decimal("3.5"))
        self.assertEqual(result[1]["credits"], Decimal("4"))
        self.assertEqual(result[1]["term_gpa"], Decimal("3"))
        self.assertEqual(result[1]["running_gpa"], Decimal("3.3"))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RepeatedCourseGPATests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="repeat-owner", password="test-pass-123")
        self.course = Course.objects.create(code="RPT101", name="Repeated", credits=3)
        self.other_course = Course.objects.create(code="RPT201", name="Other", credits=3)
        self.client.force_login(self.user)

    def attempt(self, term, letter, course=None, user=None):
        return Subject.objects.create(
            user=user or self.user, course=course or self.course, term=term, letter_grade=letter,
        )

    def assertCumulative(self, gpa, credits, user=None):
        summary = cumulative_summary(user or self.user)
        self.assertEqual(round_gpa(summary["gpa"]), Decimal(gpa))
        self.assertEqual(summary["credits"], Decimal(credits))

    def test_f_then_a_uses_only_the_retake(self):
        old = self.attempt("Fall 2025", "F")
        self.attempt("Spring 2026", "A")
        self.assertCumulative("4.00", 3)
        self.assertEqual(retaken_ids(Subject.objects.all()), {old.pk})

    def test_ungraded_p_and_w_attempts_do_not_replace_a_counted_grade(self):
        self.attempt("Fall 2025", "F")
        retake = self.attempt("Spring 2026", "")
        for letter in ("", "W", "P"):
            with self.subTest(letter=letter):
                Subject.objects.filter(pk=retake.pk).update(letter_grade=letter)
                self.assertCumulative("0.00", 3)
                self.assertEqual(retaken_ids(Subject.objects.all()), set())

    def test_lower_retake_still_replaces_a_pass(self):
        self.attempt("Fall 2025", "B")
        self.attempt("Spring 2026", "C")
        self.assertCumulative("2.00", 3)

    def test_three_attempts_use_only_the_newest_graded_one(self):
        first = self.attempt("Fall 2025", "F")
        second = self.attempt("Spring 2026", "D")
        self.attempt("Summer 2026", "B")
        self.attempt("Fall 2026", "W")
        self.assertCumulative("3.00", 3)
        self.assertEqual(retaken_ids(Subject.objects.all()), {first.pk, second.pk})

    def test_newest_comes_from_the_term_not_from_the_order_added(self):
        self.attempt("fall 2027", "A")
        self.attempt("Summer 2027", "C")
        self.attempt("Spring 2027", "F")
        self.assertCumulative("4.00", 3)

    def test_term_letter_case_does_not_matter(self):
        self.attempt("FALL 2026", "F")
        self.attempt("spring 2027", "B")
        self.assertCumulative("3.00", 3)

    def test_two_users_with_the_same_course_do_not_affect_each_other(self):
        other = get_user_model().objects.create_user(username="repeat-other")
        self.attempt("Fall 2025", "F")
        self.attempt("Spring 2026", "A", user=other)
        self.assertCumulative("0.00", 3)
        self.assertCumulative("4.00", 3, user=other)
        self.assertEqual(retaken_ids(Subject.objects.all()), set())

    def make_example(self):
        """F (3 cr) + B (3 cr), then an A retake (3 cr): 3.50."""
        failed = self.attempt("Fall 2025", "F")
        passed = self.attempt("Fall 2025", "B", course=self.other_course)
        retake = self.attempt("Spring 2026", "A")
        return failed, passed, retake

    def test_example_is_the_same_on_gpa_page_dashboard_and_new_snapshot(self):
        self.make_example()
        old_snapshot = GPASnapshot.objects.create(user=self.user, gpa=Decimal("2.33"), total_credits=9, quality_points=21)
        self.assertCumulative("3.50", 6)
        page = self.client.get(reverse("gpa"), {"mode": "all"})
        self.assertEqual((page.context["gpa_display"], page.context["credits_display"]), ("3.50", "6.0"))
        self.assertContains(page, "Retaken, not counted", count=1)
        self.assertEqual(self.client.get(reverse("dashboard")).context["gpa_card"]["gpa"], "3.50")
        self.client.post(reverse("gpa_save_snapshot"), {"label": "new"})
        snapshot = GPASnapshot.objects.get(label="new")
        self.assertEqual((snapshot.gpa, snapshot.total_credits, snapshot.quality_points), (Decimal("3.50"), 6, 21))
        old_snapshot.refresh_from_db()
        self.assertEqual(old_snapshot.gpa, Decimal("2.33"))
        self.assertEqual(Subject.objects.get(term="Fall 2025", course=self.course).letter_grade, "F")

    def test_term_gpa_keeps_the_failed_attempt(self):
        self.make_example()
        page = self.client.get(reverse("gpa"), {"mode": "term", "term": "fall 2025"})
        self.assertEqual((page.context["gpa_display"], page.context["credits_display"]), ("1.50", "6.0"))
        self.assertNotContains(page, "Retaken, not counted")

    def test_breakdown_keeps_term_gpa_and_replaces_from_the_retake_onwards(self):
        self.make_example()
        first, second = by_term_breakdown(self.user)
        self.assertEqual((first["term_gpa"], first["running_gpa"]), (Decimal("1.5"), Decimal("1.5")))
        self.assertEqual((second["term_gpa"], second["running_gpa"]), (Decimal("4"), Decimal("3.5")))
        self.assertEqual(second["running_gpa"], cumulative_summary(self.user)["gpa"])

    def test_custom_selection_compares_only_selected_attempts(self):
        failed, passed, retake = self.make_example()
        for selected, gpa, labels in (
            ([failed, passed], "1.50", 0), ([failed, passed, retake], "3.50", 1), ([failed], "0.00", 0),
        ):
            with self.subTest(gpa=gpa):
                page = self.client.get(reverse("gpa"), {"mode": "custom", "subject": [item.pk for item in selected]})
                self.assertEqual(page.context["gpa_display"], gpa)
                self.assertContains(page, "Retaken, not counted", count=labels)
                self.assertEqual(round_gpa(subjects_summary(selected)["gpa"]), Decimal(gpa))

    def test_total_credit_hours_count_a_repeated_course_once(self):
        self.make_example()
        self.assertEqual(total_subject_credit_hours(self.user), 6)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class GPAViewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="gpa-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="gpa-other", password="test-pass-123")
        self.first_course = Course.objects.create(code="GPA101", name="Physics", credits=3)
        self.second_course = Course.objects.create(code="GPA201", name="Calculus", credits=4)
        self.subject_a = Subject.objects.create(
            user=self.user, course=self.first_course, term="Fall 2025",
            letter_grade="A", grade_points=Decimal("4.00"),
        )
        self.subject_b = Subject.objects.create(
            user=self.user, course=self.second_course, term="Spring 2026",
            letter_grade="B", grade_points=Decimal("3.00"),
        )
        self.other_subject = Subject.objects.create(
            user=self.other_user, course=Course.objects.create(code="OTHER1", name="Private", credits=3),
            term="Fall 2025", letter_grade="A", grade_points=Decimal("4.00"),
        )
        self.client.force_login(self.user)

    def test_gpa_page_requires_login(self):
        self.client.logout()

        response = self.client.get(reverse("gpa"))

        self.assertRedirects(response, f"{reverse('login')}?next={reverse('gpa')}")

    def test_term_all_and_custom_modes_calculate_only_owned_subjects(self):
        term_response = self.client.get(reverse("gpa"), {"mode": "term", "term": "Fall 2025"})
        all_response = self.client.get(reverse("gpa"), {"mode": "all"})
        custom_response = self.client.get(reverse("gpa"), {
            "mode": "custom", "subject": str(self.subject_b.pk),
        })

        self.assertEqual(term_response.context["summary"]["gpa"], Decimal("4"))
        self.assertEqual(term_response.context["summary"]["credits"], Decimal("3"))
        self.assertEqual(all_response.context["gpa_display"], "3.43")
        self.assertEqual(all_response.context["summary"]["credits"], Decimal("7"))
        self.assertEqual(custom_response.context["gpa_display"], "3.00")
        self.assertEqual(custom_response.context["summary"]["credits"], Decimal("4"))
        for response in (term_response, all_response, custom_response):
            self.assertNotContains(response, "OTHER1")
            self.assertNotContains(response, "Private")

    def test_save_grades_rejects_bad_letters_and_other_users_subject_ids(self):
        invalid_letter = self.client.post(reverse("gpa_save_grades"), {
            "mode": "term", "term": "Fall 2025", f"grade_{self.subject_a.pk}": "Z",
        })
        self.assertEqual(invalid_letter.status_code, 400)
        self.subject_a.refresh_from_db()
        self.assertEqual(self.subject_a.letter_grade, "A")

        foreign_subject = self.client.post(reverse("gpa_save_grades"), {
            "mode": "all", f"grade_{self.other_subject.pk}": "F",
        })
        self.assertEqual(foreign_subject.status_code, 404)
        self.other_subject.refresh_from_db()
        self.assertEqual(self.other_subject.letter_grade, "A")

    def test_save_grades_derives_points_and_ignores_posted_points(self):
        response = self.client.post(reverse("gpa_save_grades"), {
            "mode": "term", "term": "Fall 2025",
            f"grade_{self.subject_a.pk}": "A-",
            f"points_{self.subject_a.pk}": "0.00",
        })

        self.assertRedirects(response, f"{reverse('gpa')}?mode=term&term=Fall+2025")
        self.subject_a.refresh_from_db()
        self.assertEqual(self.subject_a.letter_grade, "A-")
        self.assertEqual(self.subject_a.grade_points, Decimal("3.70"))

    def test_snapshot_uses_server_calculation_including_starting_point(self):
        GPAStart.objects.create(user=self.user, credits=Decimal("10.0"), gpa=Decimal("2.00"))

        response = self.client.post(reverse("gpa_save_snapshot"), {
            "label": "Checkpoint", "gpa": "4.00", "total_credits": "999.0",
            "quality_points": "999.00",
        })

        self.assertRedirects(response, f"{reverse('gpa')}?mode=all")
        snapshot = GPASnapshot.objects.get(user=self.user)
        self.assertEqual(snapshot.label, "Checkpoint")
        self.assertEqual(snapshot.gpa, Decimal("2.59"))
        self.assertEqual(snapshot.total_credits, Decimal("17.0"))
        self.assertEqual(snapshot.quality_points, Decimal("44.00"))

    def test_starting_point_rejects_values_out_of_range(self):
        response = self.client.post(reverse("gpa_start"), {"credits": "-1.0", "gpa": "4.5"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Enter a value between 0 and 4")
        self.assertFalse(GPAStart.objects.filter(user=self.user).exists())

    def test_cannot_delete_another_users_snapshot(self):
        snapshot = GPASnapshot.objects.create(
            user=self.other_user, gpa=Decimal("3.00"), total_credits=Decimal("12.0"),
            quality_points=Decimal("36.00"),
        )

        response = self.client.post(reverse("gpa_snapshot_delete", args=[snapshot.pk]))

        self.assertEqual(response.status_code, 404)
        self.assertTrue(GPASnapshot.objects.filter(pk=snapshot.pk).exists())

    def test_custom_mode_selection_in_query_string_renders_checked_subject_and_gpa(self):
        response = self.client.get(reverse("gpa"), {
            "mode": "custom", "subject": [str(self.subject_b.pk)],
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["gpa_display"], "3.00")
        self.assertContains(response, f'value="{self.subject_b.pk}" checked')


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], TIME_ZONE="Africa/Cairo", CURRENT_TERM="Fall 2026")
class AssessmentTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="assessment-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="assessment-other", password="test-pass-123")
        self.course = Course.objects.create(code="BIO101", name="Biology", credits=3)
        self.course_b = Course.objects.create(code="CHEM101", name="Chemistry", credits=4)
        self.subject = Subject.objects.create(user=self.user, course=self.course, term="Fall 2026")
        self.subject_b = Subject.objects.create(user=self.user, course=self.course_b, term="Spring 2027")
        self.other_subject = Subject.objects.create(user=self.other_user, course=self.course, term="Fall 2026")
        self.client.force_login(self.user)

    def make_assessment(self, **kwargs):
        defaults = {
            "subject": self.subject,
            "title": "Cell quiz",
            "type": Assessment.Type.QUIZ,
            "due_at": timezone.make_aware(datetime(2026, 10, 21, 12, 0)),
        }
        defaults.update(kwargs)
        return Assessment.objects.create(**defaults)

    def payload(self, subject=None, **kwargs):
        data = {
            "subject": (subject or self.subject).pk,
            "title": "Cell quiz",
            "type": Assessment.Type.QUIZ,
            "due_at": "2026-10-21T12:00",
            "weight": "",
            "short_note": "",
            "remind_before_minutes": "",
        }
        data.update(kwargs)
        return data

    def test_type_field_renders_two_radio_choices_and_defaults_to_quiz(self):
        form = AssessmentForm(user=self.user)
        self.assertIsInstance(form.fields["type"].widget, forms.RadioSelect)
        self.assertEqual(list(form.fields["type"].choices), list(Assessment.Type.choices))
        self.assertEqual(form["type"].value(), Assessment.Type.QUIZ)

        response = self.client.get(reverse("assessment_add"), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(response.content.decode().count('type="radio" name="type"'), 2)
        self.assertRegex(response.content.decode(), r'<input type="radio" name="type" value="quiz"[^>]*checked')
        self.assertNotContains(response, "Select an option")

    def test_missing_type_is_rejected_assignment_saves_and_edit_preselects(self):
        missing_type = self.payload()
        missing_type.pop("type")
        invalid = self.client.post(reverse("assessment_add"), missing_type)
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, "This field is required.")
        self.assertEqual(Assessment.objects.count(), 0)

        saved = self.client.post(reverse("assessment_add"), self.payload(type=Assessment.Type.ASSIGNMENT))
        self.assertRedirects(saved, reverse("assessments"))
        item = Assessment.objects.get(subject=self.subject)
        self.assertEqual(item.type, Assessment.Type.ASSIGNMENT)

        edit = self.client.get(reverse("assessment_edit", args=[item.pk]), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertRegex(edit.content.decode(), r'<input type="radio" name="type" value="assignment"[^>]*checked')

    def test_ajax_assessment_post_returns_success_json_or_422_partial(self):
        url = reverse("assessment_add")
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        invalid_data = self.payload(title="")
        invalid_data.pop("type")
        invalid = self.client.post(url, invalid_data, **headers)
        self.assertEqual(invalid.status_code, 422)
        self.assertContains(invalid, 'data-ajax-assessment-form', status_code=422)

        valid = self.client.post(url, self.payload(type=Assessment.Type.ASSIGNMENT), **headers)
        self.assertEqual(valid.status_code, 200)
        self.assertJSONEqual(valid.content, {"ok": True})
        self.assertEqual(Assessment.objects.get().type, Assessment.Type.ASSIGNMENT)

    def test_weight_and_short_note_validators(self):
        form = AssessmentForm(data=self.payload(weight="100.01"), user=self.user)
        self.assertFalse(form.is_valid())
        self.assertEqual(form.errors["weight"], ["Enter a value between 0 and 100"])
        form = AssessmentForm(data=self.payload(short_note="x" * 141), user=self.user)
        self.assertFalse(form.is_valid())
        self.assertIn("short_note", form.errors)
        for invalid_values in ({"weight": Decimal("-0.01")}, {"weight": Decimal("100.01")}, {"short_note": "x" * 141}):
            assessment = Assessment(
                subject=self.subject,
                title="Check validators",
                type=Assessment.Type.QUIZ,
                due_at=timezone.now(),
                **invalid_values,
            )
            with self.subTest(values=invalid_values), self.assertRaises(ValidationError):
                assessment.full_clean()

    def test_foreign_subject_is_rejected_and_foreign_assessment_is_private(self):
        response = self.client.post(reverse("assessment_add"), self.payload(subject=self.other_subject))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Assessment.objects.count(), 0)

        assessment = self.make_assessment(subject=self.other_subject)
        urls = [
            reverse("assessment_edit", args=[assessment.pk]),
            reverse("assessment_toggle", args=[assessment.pk]),
            reverse("assessment_delete", args=[assessment.pk]),
        ]
        responses = [self.client.get(urls[0]), self.client.post(urls[1]), self.client.post(urls[2])]
        self.assertEqual([response.status_code for response in responses], [404, 404, 404])
        self.assertTrue(Assessment.objects.filter(pk=assessment.pk).exists())

    def test_list_is_private_and_filters_combine(self):
        matching = self.make_assessment(title="Biology quiz", short_note="Visible note")
        done = self.make_assessment(title="Finished chemistry", subject=self.subject_b, type="assignment", status="done")
        private = self.make_assessment(title="Private quiz", subject=self.other_subject)

        response = self.client.get(reverse("assessments"), {
            "status": "pending", "type": "quiz", "subject": self.subject.pk, "term": "Fall 2026",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Biology quiz")
        self.assertContains(response, "Visible note")
        self.assertNotContains(response, "Finished chemistry")
        self.assertNotContains(response, "Private quiz")
        self.assertEqual([item.pk for item in response.context["items"]], [matching.pk])
        self.assertFalse(Assessment.objects.filter(pk=private.pk, subject__user=self.user).exists())

    def test_ordering_is_pending_due_ascending_then_done_due_descending(self):
        late = self.make_assessment(title="Later", due_at=timezone.make_aware(datetime(2026, 10, 23, 12)))
        early = self.make_assessment(title="Earlier", due_at=timezone.make_aware(datetime(2026, 10, 20, 12)))
        done_old = self.make_assessment(title="Done old", status="done", due_at=timezone.make_aware(datetime(2026, 10, 19, 12)))
        done_new = self.make_assessment(title="Done new", status="done", due_at=timezone.make_aware(datetime(2026, 10, 24, 12)))
        response = self.client.get(reverse("assessments"), {"term": "all"})
        self.assertEqual([item.pk for item in response.context["items"]], [early.pk, late.pk, done_new.pk, done_old.pk])

    def test_toggle_done_and_back_redirects_to_next(self):
        item = self.make_assessment()
        next_url = reverse("assessments") + "?term=all"
        for expected in (Assessment.Status.DONE, Assessment.Status.PENDING):
            response = self.client.post(reverse("assessment_toggle", args=[item.pk]), {"next": next_url})
            self.assertRedirects(response, next_url)
            item.refresh_from_db()
            self.assertEqual(item.status, expected)

    def test_due_labels_and_overdue_helpers_use_fixed_time(self):
        now = timezone.make_aware(datetime(2026, 10, 17, 12, 0))
        self.assertEqual(due_date_label(now, now=now), "Today, 12:00 PM")
        self.assertEqual(due_date_label(now + timedelta(days=1), now=now), "Tomorrow")
        self.assertEqual(due_date_label(now + timedelta(days=3), now=now), "Oct 20")
        self.assertEqual(due_date_label(now - timedelta(days=1), now=now, overdue=True), "Overdue · Oct 16")

        actual_now = timezone.now()
        overdue = self.make_assessment(title="Past", due_at=actual_now - timedelta(hours=1))
        upcoming = self.make_assessment(title="Future", due_at=actual_now + timedelta(days=1))
        self.assertTrue(overdue.is_overdue)
        self.assertFalse(upcoming.is_overdue)
        self.assertEqual(list(overdue_assessments(self.user, now=actual_now)), [overdue])
        self.assertEqual(list(upcoming_assessments(self.user, now=actual_now)), [upcoming])
        self.assertEqual(list(upcoming_assessments(self.user, now=actual_now, days=2, limit=1)), [upcoming])

    def test_ajax_partial_validation_and_success(self):
        url = reverse("assessment_add")
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        response = self.client.get(url, **headers)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-ajax-assessment-form")
        invalid = self.client.post(url, self.payload(title=""), **headers)
        self.assertEqual(invalid.status_code, 422)
        self.assertContains(invalid, "This field is required.", status_code=422)
        valid = self.client.post(url, self.payload(), **headers)
        self.assertEqual(valid.status_code, 200)
        self.assertJSONEqual(valid.content, {"ok": True})

    def test_external_next_is_rejected(self):
        response = self.client.post(reverse("assessment_add"), {**self.payload(), "next": "https://example.com/"})
        self.assertRedirects(response, reverse("assessments"))

    def test_deleting_subject_cascades_assessments(self):
        item = self.make_assessment()
        self.subject.delete()
        self.assertFalse(Assessment.objects.filter(pk=item.pk).exists())

    def test_subject_detail_shows_pending_assessments_and_add_dialog_link(self):
        self.make_assessment(title="Upcoming cells", short_note="Review the diagrams")
        self.make_assessment(title="Completed cells", status="done")
        response = self.client.get(reverse("subject_detail", args=[self.subject.pk]))
        self.assertContains(response, "Upcoming cells")
        self.assertContains(response, "Review the diagrams")
        self.assertNotContains(response, "Completed cells")
        self.assertContains(response, "Add deadline")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2026")
@override_settings(SESSION_COOKIE_AGE=LONG_SESSION)
class DashboardTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="dashboard-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="dashboard-other", password="test-pass-123")
        self.course = Course.objects.create(code="DASH101", name="Dashboard Science", credits=3)
        self.subject = Subject.objects.create(
            user=self.user, course=self.course, term="Fall 2026", letter_grade="A",
        )
        self.client.force_login(self.user)
        self.url = reverse("dashboard")
        self.today = date(2026, 12, 14)  # Monday
        self.now = timezone.make_aware(datetime(2026, 12, 14, 9, 0))

    def _get_dashboard(self):
        with patch("planner.schedule_utils.timezone.localdate", return_value=self.today), \
             patch("planner.dashboard_utils.timezone.now", return_value=self.now):
            return self.client.get(self.url)

    def test_login_required(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")

    def test_lectures_are_for_today_and_owned_current_term_subjects(self):
        Lecture.objects.create(subject=self.subject, day_of_week="mon", start_time=time(10), end_time=time(11), room="A12")
        old_term = Subject.objects.create(
            user=self.user, course=Course.objects.create(code="OLD1", name="Old term", credits=3), term="Spring 2026",
        )
        Lecture.objects.create(subject=old_term, day_of_week="mon", start_time=time(8), end_time=time(9))
        other_subject = Subject.objects.create(
            user=self.other_user, course=Course.objects.create(code="PRIV1", name="Private subject", credits=3), term="Fall 2026",
        )
        Lecture.objects.create(subject=other_subject, day_of_week="mon", start_time=time(12), end_time=time(13))

        response = self._get_dashboard()

        self.assertContains(response, "Dashboard Science")
        self.assertContains(response, "10:00 AM")
        self.assertContains(response, '<span class="lecture-room user-text" dir="auto">A12</span>')
        self.assertNotContains(response, "Old term")
        self.assertNotContains(response, "Private subject")

    def test_gpa_matches_all_mode_including_starting_point_and_empty_state(self):
        GPAStart.objects.create(user=self.user, credits=Decimal("10.0"), gpa=Decimal("2.00"))
        gpa_page = self.client.get(reverse("gpa"), {"mode": "all"})
        dashboard = self._get_dashboard()
        self.assertEqual(dashboard.context["gpa_card"]["gpa"], gpa_page.context["gpa_display"])
        self.assertEqual(dashboard.context["gpa_card"]["credits"], Decimal("13"))

        self.subject.letter_grade = ""
        self.subject.save(update_fields=["letter_grade"])
        GPAStart.objects.filter(user=self.user).delete()
        empty = self._get_dashboard()
        self.assertContains(empty, "Add grades to see your GPA.")
        self.assertEqual(empty.context["gpa_card"]["gpa"], "—")

    def test_deadlines_show_pending_future_items_sorted_and_overdue_badge(self):
        def add_assessment(owner, title, due, status=Assessment.Status.PENDING):
            subject = self.subject if owner == self.user else Subject.objects.create(
                user=owner, course=Course.objects.create(code="OTHER2", name="Other class", credits=3), term="Fall 2026",
            )
            return Assessment.objects.create(subject=subject, title=title, type=Assessment.Type.QUIZ, due_at=due, status=status)

        add_assessment(self.user, "Later deadline", self.now + timedelta(days=2))
        add_assessment(self.user, "Soon deadline", self.now + timedelta(days=1))
        add_assessment(self.user, "Overdue item", self.now - timedelta(days=1))
        add_assessment(self.user, "Completed item", self.now + timedelta(days=3), Assessment.Status.DONE)
        add_assessment(self.other_user, "Private deadline", self.now + timedelta(hours=1))

        response = self._get_dashboard()

        self.assertLess(response.content.index(b"Soon deadline"), response.content.index(b"Later deadline"))
        self.assertContains(response, "1 overdue")
        self.assertNotContains(response, "Overdue item")
        self.assertNotContains(response, "Completed item")
        self.assertNotContains(response, "Private deadline")

    def test_new_lecture_assessment_and_grade_changes_are_live(self):
        first = self._get_dashboard()
        self.assertContains(first, "No classes today.")
        self.assertContains(first, "No upcoming deadlines.")
        Lecture.objects.create(subject=self.subject, day_of_week="mon", start_time=time(11), end_time=time(12), room="B4")
        Assessment.objects.create(
            subject=self.subject, title="Fresh assessment", type=Assessment.Type.ASSIGNMENT,
            due_at=self.now + timedelta(days=1),
        )
        second = self._get_dashboard()
        self.assertContains(second, "B4")
        self.assertContains(second, "Fresh assessment")
        old_gpa = second.context["gpa_card"]["gpa"]
        self.subject.letter_grade = "F"
        self.subject.save(update_fields=["letter_grade"])
        third = self._get_dashboard()
        self.assertNotEqual(third.context["gpa_card"]["gpa"], old_gpa)

    def test_deadline_details_and_dashboard_refresh_after_edit_toggle_and_delete(self):
        item = Assessment.objects.create(
            subject=self.subject, title="Due dashboard details", type=Assessment.Type.QUIZ,
            due_at=self.now + timedelta(days=1), weight=Decimal("1.25"), short_note="Bring lab notes",
        )
        response = self._get_dashboard()
        self.assertContains(response, "DASH101 · Dashboard Science")
        self.assertContains(response, "Quiz")
        due_local = timezone.localtime(item.due_at)
        hour = due_local.hour % 12 or 12
        expected_due_label = f"{due_local.strftime('%a, %b')} {due_local.day} · {hour}:{due_local.minute:02d} {'AM' if due_local.hour < 12 else 'PM'}"
        self.assertContains(response, expected_due_label)
        self.assertContains(response, "1.25%")
        self.assertContains(response, "Bring lab notes")
        self.assertContains(response, "1d 0h left")

        edit_url = reverse("assessment_edit", args=[item.pk])
        edit_response = self.client.post(edit_url, {
            "subject": self.subject.pk, "title": "Edited dashboard deadline",
            "type": Assessment.Type.ASSIGNMENT, "due_at": "2026-12-16T14:45",
            "weight": "2.5", "short_note": "Updated note", "remind_before_minutes": "",
        })
        self.assertEqual(edit_response.status_code, 302)
        edited = self._get_dashboard()
        self.assertContains(edited, "Edited dashboard deadline")
        self.assertContains(edited, "Assignment")
        self.assertContains(edited, "Updated note")
        self.assertNotContains(edited, "Due dashboard details")

        self.client.post(reverse("assessment_toggle", args=[item.pk]))
        done = self._get_dashboard()
        self.assertNotContains(done, "Edited dashboard deadline")
        self.client.post(reverse("assessment_toggle", args=[item.pk]))
        pending_again = self._get_dashboard()
        self.assertContains(pending_again, "Edited dashboard deadline")
        self.client.post(reverse("assessment_delete", args=[item.pk]))
        deleted = self._get_dashboard()
        self.assertNotContains(deleted, "Edited dashboard deadline")
        self.assertContains(deleted, "No upcoming deadlines.")

    def test_other_users_data_never_appears(self):
        private_subject = Subject.objects.create(
            user=self.other_user, course=Course.objects.create(code="SECRET", name="Secret course", credits=9), term="Fall 2026",
        )
        Task.objects.create(user=self.other_user, title="Secret task")
        Assessment.objects.create(
            subject=private_subject, title="Secret deadline", type=Assessment.Type.QUIZ,
            due_at=self.now + timedelta(days=1),
        )

        response = self._get_dashboard()

        self.assertNotContains(response, "Secret course")
        self.assertNotContains(response, "Secret task")
        self.assertNotContains(response, "Secret deadline")

    def test_time_left_label_boundaries_and_urgency(self):
        now = timezone.make_aware(datetime(2026, 12, 14, 9, 0))
        cases = [
            (timedelta(days=4), ("4d 0h left", "gray")),
            (timedelta(days=3), ("3d 0h left", "yellow")),
            (timedelta(days=1), ("1d 0h left", "red")),
            (timedelta(hours=5, minutes=12), ("5h 12m left", "red")),
            (timedelta(minutes=42), ("42m left", "red")),
            (timedelta(0), ("Due now", "red")),
            (-timedelta(minutes=30), ("Due now", "red")),
            (-timedelta(hours=3, minutes=10), ("Overdue by 3h 10m", "red")),
        ]
        for offset, expected in cases:
            with self.subTest(offset=offset):
                self.assertEqual(time_left_label(now + offset, now), expected)

    def test_dashboard_deadline_and_tasks_use_structured_countdowns(self):
        item = Assessment.objects.create(
            subject=self.subject, title="Structured deadline", type=Assessment.Type.QUIZ,
            due_at=self.now + timedelta(hours=5, minutes=12), short_note="Review chapter 2",
        )
        Task.objects.create(user=self.user, title="Tomorrow task", priority="high", due_at=self.now + timedelta(days=1))
        Task.objects.create(user=self.user, title="Undated task", priority="low")
        response = self._get_dashboard()
        html = response.content.decode()
        self.assertIn("Structured deadline", html)
        self.assertIn('<span class="item-title user-text" dir="auto">Structured deadline</span><span class="deadline-meta">', html)
        self.assertIn('class="item-meta deadline-due"', html)
        self.assertIn('class="item-meta deadline-subject"', html)
        self.assertNotIn("AMCMPN325", html)
        self.assertIn("Mon, Dec 14 · 2:12 PM", html)
        self.assertIn('data-due="2026-12-14T14:12:00+02:00"', html)
        self.assertIn("5h 12m left", html)
        self.assertIn("Quiz", html)
        self.assertNotIn("file-icon", html)
        self.assertLess(html.index("Tomorrow task"), html.index("Undated task"))
        self.assertIn("No due date", html)
        self.assertIn("High", html)
        self.assertIn("Low", html)
        self.assertLess(html.index("Review chapter 2"), html.index("5h 12m left"))


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2026")
class NoteTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="note-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="note-other", password="test-pass-123")
        self.subject = Subject.objects.create(
            user=self.user, course=Course.objects.create(code="NOTE101", name="Note Science", credits=3), term="Fall 2026",
        )
        self.other_subject = Subject.objects.create(
            user=self.user, course=Course.objects.create(code="NOTE201", name="Other Subject", credits=4), term="Spring 2027",
        )
        self.foreign_subject = Subject.objects.create(
            user=self.other_user, course=Course.objects.create(code="PRIVNOTE", name="Private Subject", credits=3), term="Fall 2026",
        )
        self.lecture = Lecture.objects.create(
            subject=self.subject, day_of_week="mon", start_time=time(9), end_time=time(10), room="N1",
        )
        self.other_lecture = Lecture.objects.create(
            subject=self.other_subject, day_of_week="tue", start_time=time(11), end_time=time(12), room="N2",
        )
        self.foreign_lecture = Lecture.objects.create(
            subject=self.foreign_subject, day_of_week="wed", start_time=time(13), end_time=time(14), room="N3",
        )
        self.client.force_login(self.user)

    def payload(self, **kwargs):
        data = {"subject": self.subject.pk, "lecture": "", "title": "Study outline", "body": "First line\nSecond line"}
        data.update(kwargs)
        return data

    def make_note(self, **kwargs):
        values = {"user": self.user, "subject": self.subject, "body": "Private note body"}
        values.update(kwargs)
        return Note.objects.create(**values)

    def note_ids(self, response):
        return [card["note"].pk for card in response.context["note_cards"]]

    def test_login_required_on_every_note_url(self):
        note = self.make_note()
        urls = [
            ("GET", reverse("notes")),
            ("GET", reverse("note_add")),
            ("GET", reverse("note_edit", args=[note.pk])),
            ("POST", reverse("note_delete", args=[note.pk])),
        ]
        self.client.logout()
        for method, url in urls:
            with self.subTest(method=method, url=url):
                response = getattr(self.client, method.lower())(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("login"), response.url)

    def test_create_subject_and_lecture_notes_and_reject_invalid_ownership(self):
        standalone = self.client.post(reverse("note_add"), self.payload())
        self.assertRedirects(standalone, reverse("notes"))
        lecture_note = self.client.post(reverse("note_add"), self.payload(lecture=self.lecture.pk, title="Lecture notes"))
        self.assertRedirects(lecture_note, reverse("notes"))
        self.assertEqual(Note.objects.filter(user=self.user).count(), 2)
        self.assertEqual(Note.objects.get(title="Lecture notes").lecture, self.lecture)

        mismatch = self.client.post(reverse("note_add"), self.payload(lecture=self.other_lecture.pk))
        foreign_subject = self.client.post(reverse("note_add"), self.payload(subject=self.foreign_subject.pk))
        foreign_lecture = self.client.post(reverse("note_add"), self.payload(lecture=self.foreign_lecture.pk))
        self.assertEqual([mismatch.status_code, foreign_subject.status_code, foreign_lecture.status_code], [200, 200, 200])
        self.assertEqual(Note.objects.filter(user=self.user).count(), 2)

    def test_form_preselects_and_locks_subject_and_lecture_from_query(self):
        url = f"{reverse('note_add')}?subject={self.subject.pk}&lecture={self.lecture.pk}"
        response = self.client.get(url, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertContains(response, "NOTE101 - Note Science")
        self.assertContains(response, "Monday · 09:00")
        form = NoteForm(user=self.user)
        self.assertEqual(form.lecture_subject_map[str(self.lecture.pk)], self.subject.pk)
        self.assertNotIn(str(self.foreign_lecture.pk), form.lecture_subject_map)
        mismatch_url = f"{reverse('note_add')}?subject={self.subject.pk}&lecture={self.other_lecture.pk}"
        self.assertEqual(self.client.get(mismatch_url).status_code, 404)

    def test_list_filters_combine_and_only_show_the_users_notes(self):
        subject_note = self.make_note(title="Subject study", body="Searchable zebra text")
        lecture_note = self.make_note(title="Lecture study", body="Lecture search term", lecture=self.lecture)
        other_lecture_note = self.make_note(
            title="Second lecture", subject=self.other_subject, body="Different subject", lecture=self.other_lecture,
        )
        Note.objects.create(user=self.other_user, subject=self.foreign_subject, title="Secret zebra", body="Secret searchable zebra")

        all_notes = self.client.get(reverse("notes"), {"term": "all"})
        self.assertEqual(set(self.note_ids(all_notes)), {subject_note.pk, lecture_note.pk})
        subject_filter = self.client.get(reverse("notes"), {"subject": self.subject.pk})
        self.assertEqual(set(self.note_ids(subject_filter)), {subject_note.pk, lecture_note.pk})
        combined = self.client.get(reverse("notes"), {
            "subject": self.subject.pk, "lecture": self.lecture.pk, "q": "lecture", "scope": "lecture",
        })
        self.assertEqual(self.note_ids(combined), [lecture_note.pk])
        whole_only = self.client.get(reverse("notes"), {"subject": self.subject.pk, "scope": "whole"})
        self.assertEqual(self.note_ids(whole_only), [subject_note.pk])
        lecture_only = self.client.get(reverse("notes"), {"subject": self.subject.pk, "scope": "lecture"})
        self.assertEqual(self.note_ids(lecture_only), [lecture_note.pk])
        searched = self.client.get(reverse("notes"), {"q": "secret zebra"})
        self.assertEqual(self.note_ids(searched), [])
        self.assertNotContains(all_notes, "Secret zebra")

    def test_edit_updates_body_timestamp_and_external_next_is_rejected(self):
        note = self.make_note(title="Old title", body="Old body")
        previous = note.updated_at
        changed_at = previous + timedelta(hours=1)
        with patch("django.db.models.fields.timezone.now", return_value=changed_at):
            response = self.client.post(reverse("note_edit", args=[note.pk]), self.payload(
                title="New title", body="Updated body", next="https://example.com/",
            ))
        self.assertRedirects(response, reverse("notes"))
        note.refresh_from_db()
        self.assertEqual(note.body, "Updated body")
        self.assertGreater(note.updated_at, previous)

    def test_delete_requires_post_and_removes_only_the_owned_note(self):
        own_note = self.make_note(title="Mine")
        foreign_note = Note.objects.create(user=self.other_user, subject=self.foreign_subject, title="Theirs", body="Keep")
        self.assertEqual(self.client.get(reverse("note_delete", args=[own_note.pk])).status_code, 405)
        response = self.client.post(reverse("note_delete", args=[own_note.pk]))
        self.assertRedirects(response, reverse("notes"))
        self.assertFalse(Note.objects.filter(pk=own_note.pk).exists())
        self.assertTrue(Note.objects.filter(pk=foreign_note.pk).exists())
        self.assertEqual(self.client.get(reverse("note_edit", args=[foreign_note.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("note_delete", args=[foreign_note.pk])).status_code, 404)

    def test_ajax_create_errors_and_success_and_note_persists_on_a_new_request(self):
        url = reverse("note_add")
        headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        invalid = self.client.post(url, self.payload(body=""), **headers)
        self.assertEqual(invalid.status_code, 422)
        self.assertContains(invalid, "This field is required.", status_code=422)
        valid = self.client.post(url, self.payload(title="Persisted"), **headers)
        self.assertEqual(valid.status_code, 200)
        self.assertJSONEqual(valid.content, {"ok": True})
        persisted = Note.objects.get(title="Persisted")
        page_response = self.client.get(reverse("notes"))
        self.assertIn(persisted.pk, self.note_ids(page_response))

    def test_lecture_deletion_keeps_note_and_subject_deletion_removes_notes(self):
        lecture_note = self.make_note(lecture=self.lecture)
        self.client.post(reverse("lecture_delete", args=[self.lecture.pk]))
        lecture_note.refresh_from_db()
        self.assertIsNone(lecture_note.lecture)

        subject_note = self.make_note(subject=self.other_subject, title="Remove with subject")
        detail = self.client.get(reverse("subject_detail", args=[self.other_subject.pk]))
        self.assertContains(detail, "This will also delete 1 notes")
        self.client.post(reverse("subject_delete", args=[self.other_subject.pk]))
        self.assertFalse(Note.objects.filter(pk=subject_note.pk).exists())

    def test_subject_detail_schedule_counts_and_dashboard_recent_notes_are_scoped(self):
        own_a = self.make_note(title="First note", lecture=self.lecture)
        own_b = self.make_note(title="Second note", lecture=self.lecture)
        Note.objects.create(user=self.other_user, subject=self.foreign_subject, title="Private dashboard note", body="Do not show")

        detail = self.client.get(reverse("subject_detail", args=[self.subject.pk]))
        schedule = self.client.get(reverse("schedule"))
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(detail, "First note")
        self.assertContains(detail, 'data-subject-note-count>2</span>')
        self.assertContains(detail, 'aria-label="2 notes"')
        self.assertNotContains(detail, "Private dashboard note")
        self.assertContains(schedule, 'aria-label="2 notes"')
        self.assertContains(dashboard, "First note")
        self.assertNotContains(dashboard, "Private dashboard note")
        self.assertEqual(set(self.note_ids(self.client.get(reverse("notes")))), {own_a.pk, own_b.pk})


@override_settings(CURRENT_TERM="Fall 2027")
class CurrentTermScopeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="term-owner", password="pass123")
        self.other_user = get_user_model().objects.create_user(username="term-other", password="pass123")
        self.client.force_login(self.user)

    def make_subject(self, user, code, term):
        course = Course.objects.create(code=code, name=f"Course {code}", credits=3)
        return Subject.objects.create(user=user, course=course, term=term)

    def test_lecture_kind_defaults_to_lecture_and_add_form_saves_each_kind(self):
        subject = self.make_subject(self.user, "TYPE101", "fall 2027")
        existing = Lecture.objects.create(subject=subject, day_of_week="sun", start_time=time(8), end_time=time(9))
        self.assertEqual(existing.kind, Lecture.KIND_LECTURE)
        for index, kind in enumerate((Lecture.KIND_LECTURE, Lecture.KIND_SECTION, Lecture.KIND_LAB)):
            response = self.client.post(reverse("lecture_add"), {
                "term": "Fall 2027", "subject": subject.pk, "kind": kind,
                "day_of_week": "mon", "start_time": f"{9 + index:02d}:00",
                "end_time": f"{10 + index:02d}:00", "room": f"R{index}",
                "remind_before_minutes": "",
            })
            self.assertEqual(response.status_code, 302)
        self.assertEqual(
            list(Lecture.objects.filter(subject=subject).order_by("pk").values_list("kind", flat=True)),
            ["lecture", "lecture", "section", "lab"],
        )

    def test_kind_validation_foreign_subject_and_editing_kind(self):
        subject = self.make_subject(self.user, "VALID101", "Fall 2027")
        foreign = self.make_subject(self.other_user, "FOREIGN101", "Fall 2027")
        payload = {
            "term": "Fall 2027", "subject": subject.pk, "kind": "section",
            "day_of_week": "mon", "start_time": "10:00", "end_time": "11:00",
            "room": "A1", "remind_before_minutes": "",
        }
        invalid = self.client.post(reverse("lecture_add"), {**payload, "kind": "seminar"})
        self.assertContains(invalid, "Select a valid choice", status_code=200)
        foreign_response = self.client.post(reverse("lecture_add"), {**payload, "subject": foreign.pk})
        self.assertContains(foreign_response, "Choose a subject from the current term (Fall 2027).")
        lab = Lecture.objects.create(subject=subject, kind=Lecture.KIND_LAB, day_of_week="tue", start_time=time(12), end_time=time(13))
        edit = self.client.post(reverse("lecture_edit", args=[lab.pk]), {**payload, "kind": Lecture.KIND_LECTURE})
        self.assertEqual(edit.status_code, 302)
        lab.refresh_from_db()
        self.assertEqual(lab.kind, Lecture.KIND_LECTURE)

    def test_schedule_dashboard_and_note_choices_show_kind(self):
        upper = self.make_subject(self.user, "UPTYPE101", "Fall 2027")
        lower = self.make_subject(self.user, "LOWTYPE101", "fall 2027")
        old = self.make_subject(self.user, "OLDTYPE101", "Spring 2027")
        section = Lecture.objects.create(subject=upper, kind=Lecture.KIND_SECTION, day_of_week="sun", start_time=time(9), end_time=time(10))
        lab = Lecture.objects.create(subject=lower, kind=Lecture.KIND_LAB, day_of_week="sun", start_time=time(10), end_time=time(11))
        Lecture.objects.create(subject=old, kind=Lecture.KIND_LAB, day_of_week="sun", start_time=time(11), end_time=time(12))
        schedule = self.client.get(reverse("schedule"), {"term": "all"})
        self.assertContains(schedule, 'class="lecture-kind-badge kind-section">Section')
        self.assertContains(schedule, 'class="lecture-kind-badge kind-lab">Lab')
        self.assertNotContains(schedule, "OLDTYPE101")
        note_form = NoteForm(user=self.user)
        options = dict(note_form.fields["lecture"].choices)
        self.assertIn("Section", options[section.pk])
        self.assertIn("Lab", options[lab.pk])
        with patch("planner.schedule_utils.timezone.localdate", return_value=date(2027, 1, 3)):
            dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, "Today's classes")
        self.assertContains(dashboard, "Section")
        self.assertContains(dashboard, "Lab")

    def test_forms_limit_subject_choices_and_reject_other_terms(self):
        current = self.make_subject(self.user, "NOW101", "fall 2027")
        old = self.make_subject(self.user, "OLD101", "Spring 2027")
        foreign = self.make_subject(self.other_user, "PRIV101", "Fall 2027")
        lecture = LectureForm(user=self.user, term="Fall 2027")
        assessment = AssessmentForm(user=self.user)
        note = NoteForm(user=self.user)
        for form in (lecture, assessment, note):
            self.assertEqual(set(form.fields["subject"].queryset.values_list("pk", flat=True)), {current.pk})
            self.assertNotIn(foreign.pk, form.fields["subject"].queryset.values_list("pk", flat=True))
        invalid_lecture = LectureForm({"term":"Fall 2027", "subject":old.pk, "day_of_week":"mon", "start_time":"09:00", "end_time":"10:00"}, user=self.user)
        invalid_assessment = AssessmentForm({"subject":old.pk, "title":"Past", "type":"quiz", "due_at":"2027-12-01T12:30"}, user=self.user)
        invalid_note = NoteForm({"subject":old.pk, "lecture":"", "title":"Past", "body":"Past"}, user=self.user)
        for form in (invalid_lecture, invalid_assessment, invalid_note):
            self.assertFalse(form.is_valid())
            self.assertEqual(form.errors["subject"], ["Choose a subject from the current term (Fall 2027)."])

    def test_editing_existing_old_term_items_keeps_their_subject_selectable(self):
        old = self.make_subject(self.user, "EDIT101", "Spring 2027")
        lecture_item = Lecture.objects.create(subject=old, day_of_week="mon", start_time=time(9), end_time=time(10))
        assessment_item = Assessment.objects.create(subject=old, title="Old quiz", type="quiz", due_at=timezone.make_aware(datetime(2027, 12, 1, 12)))
        note_item = Note.objects.create(user=self.user, subject=old, body="Old note")
        forms = [
            LectureForm({"term":"Spring 2027", "subject":old.pk, "day_of_week":"mon", "start_time":"09:00", "end_time":"10:00"}, instance=lecture_item, user=self.user),
            AssessmentForm({"subject":old.pk, "title":"Old quiz", "type":"quiz", "due_at":"2027-12-01T12:00"}, instance=assessment_item, user=self.user),
            NoteForm({"subject":old.pk, "lecture":"", "title":"", "body":"Updated"}, instance=note_item, user=self.user),
        ]
        for form in forms:
            self.assertTrue(form.is_valid(), form.errors)

    def test_previous_term_subject_detail_hides_add_actions_but_keeps_existing_content(self):
        old = self.make_subject(self.user, "DETAIL101", "Spring 2027")
        Assessment.objects.create(subject=old, title="Historic quiz", type="quiz", due_at=timezone.make_aware(datetime(2027, 1, 1, 12)))
        response = self.client.get(reverse("subject_detail", args=[old.pk]))
        self.assertContains(response, "Historic quiz")
        self.assertContains(response, "This subject belongs to Spring 2027")
        self.assertNotContains(response, "Add lecture")
        self.assertNotContains(response, "Add deadline")
        self.assertNotContains(response, ">Add note<")

    def test_subjects_default_group_case_variants_and_all_scope(self):
        upper = self.make_subject(self.user, "UP101", "Fall 2027")
        lower = self.make_subject(self.user, "LOW101", "fall 2027")
        old = self.make_subject(self.user, "OLD101", "Spring 2027")
        self.make_subject(self.other_user, "PRIV1", "Fall 2027")
        response = self.client.get(reverse("subjects"))
        self.assertEqual({subject.pk for subject in response.context["subjects"]}, {upper.pk, lower.pk})
        self.assertEqual(response.context["current_subject_count"], 2)
        self.assertTrue(response.context["current_term_active"])
        self.assertContains(response, "Current semester")
        html = response.content.decode()
        self.assertLess(html.index("current-semester-tab active"), html.index("All <span>"))
        self.assertEqual((upper.term, lower.term), ("Fall 2027", "fall 2027"))
        all_response = self.client.get(reverse("subjects"), {"term": "all"})
        self.assertEqual({subject.pk for subject in all_response.context["subjects"]}, {upper.pk, lower.pk, old.pk})

    def test_cumulative_credit_hours_ignore_term_search_and_other_users(self):
        upper = self.make_subject(self.user, "UP101", "Fall 2027")
        lower = self.make_subject(self.user, "LOW101", "fall 2027")
        old = self.make_subject(self.user, "OLD101", "Spring 2027")
        self.make_subject(self.other_user, "PRIV1", "Fall 2027")
        expected_total = upper.course.credits + lower.course.credits + old.course.credits

        default_response = self.client.get(reverse("subjects"))
        all_response = self.client.get(reverse("subjects"), {"term": "all"})
        specific_response = self.client.get(reverse("subjects"), {"term": "Spring 2027"})
        search_response = self.client.get(reverse("subjects"), {"term": "all", "q": "no-match"})

        for response in (default_response, all_response, specific_response, search_response):
            self.assertEqual(response.context["total_credit_hours"], expected_total)
            self.assertContains(response, f"Total credit hours across all terms: {expected_total}")
        self.assertEqual(default_response.context["current_subject_count"], 2)
        self.assertEqual(all_response.context["total_count"], 3)
        self.assertEqual(specific_response.context["term_tabs"][0]["count"], 1)
        self.assertNotContains(default_response, "All terms")

    def test_credit_hour_helper_returns_zero_without_subjects(self):
        self.assertEqual(total_subject_credit_hours(self.user), 0)

    def test_credit_hour_label_and_number_formatting(self):
        self.make_subject(self.user, "ONE101", "Fall 2027")
        one_course = Course.objects.get(code="ONE101")
        one_course.credits = 1
        one_course.save(update_fields=["credits"])
        response = self.client.get(reverse("subjects"))
        self.assertContains(response, "credit hour</span>")
        self.assertContains(response, "<strong>1</strong>")
        self.assertEqual(Template('{{ value|floatformat:"-1" }}').render(Context({"value": 21.0})), "21")
        self.assertEqual(Template('{{ value|floatformat:"-1" }}').render(Context({"value": 2.5})), "2.5")

    def test_new_subject_is_stored_canonically_and_case_variant_is_not_duplicated(self):
        existing = self.make_subject(self.user, "DUP101", "fall 2027")
        new_course = Course.objects.create(code="NEW101", name="New course", credits=4)
        response = self.client.post(reverse("subject_add"), json.dumps({
            "term": "fall 2027", "items": [{"course_id": new_course.pk, "instructor": ""}],
        }), content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Subject.objects.get(course=new_course, user=self.user).term, "Fall 2027")
        duplicate = self.client.post(reverse("subject_add"), json.dumps({
            "term": "Fall 2027", "items": [{"course_id": existing.course_id, "instructor": ""}],
        }), content_type="application/json")
        self.assertEqual(duplicate.json()["created"], 0)
        existing.refresh_from_db()
        self.assertEqual(existing.term, "fall 2027")

    def test_subject_form_canonicalizes_term(self):
        existing = self.make_subject(self.user, "FORM101", "fall 2027")
        form = SubjectForm({"term": " fall   2027 ", "instructor": "", "letter_grade": "", "grade_points": ""}, instance=existing, user=self.user)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["term"], "Fall 2027")

    def test_schedule_is_always_current_term_and_deduplicates_case_variants(self):
        current = self.make_subject(self.user, "SCH101", "Fall 2027")
        legacy = self.make_subject(self.user, "SCH102", "fall 2027")
        old = self.make_subject(self.user, "SCH103", "Spring 2027")
        Lecture.objects.create(subject=current, day_of_week="mon", start_time=time(9), end_time=time(10), room="A1")
        Lecture.objects.create(subject=legacy, day_of_week="tue", start_time=time(10), end_time=time(11), room="A2")
        Lecture.objects.create(subject=old, day_of_week="wed", start_time=time(11), end_time=time(12), room="B1")
        response = self.client.get(reverse("schedule"))
        lectures = [lecture for day in response.context["day_cards"] for lecture in day["lectures"]]
        self.assertEqual({lecture.room for lecture in lectures}, {"A1", "A2"})
        all_response = self.client.get(reverse("schedule"), {"term": "all"})
        all_lectures = [lecture for day in all_response.context["day_cards"] for lecture in day["lectures"]]
        self.assertEqual({lecture.pk for lecture in all_lectures}, {lecture.pk for lecture in lectures})
        self.assertNotContains(response, 'name="term"')
        self.assertContains(response, "Current semester")

    def test_assessment_counts_and_filters_always_follow_current_term(self):
        current = self.make_subject(self.user, "ASM101", "Fall 2027")
        legacy = self.make_subject(self.user, "ASM102", "fall 2027")
        old = self.make_subject(self.user, "ASM103", "Spring 2027")
        due = timezone.make_aware(datetime(2027, 11, 1, 12, 0))
        Assessment.objects.create(subject=current, title="Current pending", type="quiz", due_at=due)
        Assessment.objects.create(subject=legacy, title="Current done", type="assignment", due_at=due, status=Assessment.Status.DONE)
        Assessment.objects.create(subject=old, title="Old quiz", type="quiz", due_at=due)
        response = self.client.get(reverse("assessments"))
        self.assertEqual([item.title for item in response.context["items"]], ["Current pending", "Current done"])
        self.assertEqual(response.context["counts"], {"all": 2, "pending": 1, "done": 1})
        self.assertEqual(response.context["pending_count"], 1)
        all_response = self.client.get(reverse("assessments"), {"term": "all"})
        self.assertEqual(all_response.context["counts"]["all"], 2)
        filtered = self.client.get(reverse("assessments"), {
            "term": "all", "status": "pending", "type": "quiz", "subject": old.pk,
        })
        self.assertEqual([item.title for item in filtered.context["items"]], ["Current pending"])

    def test_notes_always_show_only_current_term(self):
        current = self.make_subject(self.user, "NOT101", "fall 2027")
        old = self.make_subject(self.user, "NOT102", "Spring 2027")
        Note.objects.create(user=self.user, subject=current, body="Current note")
        Note.objects.create(user=self.user, subject=old, body="Old note")
        foreign = self.make_subject(self.other_user, "PRN101", "Fall 2027")
        Note.objects.create(user=self.other_user, subject=foreign, body="Private note")
        response = self.client.get(reverse("notes"))
        self.assertEqual([item["note"].body for item in response.context["note_cards"]], ["Current note"])
        self.assertContains(response, "Fall 2027")
        self.assertNotContains(response, "Private note")
        all_response = self.client.get(reverse("notes"), {"term": "all"})
        self.assertEqual({item["note"].body for item in all_response.context["note_cards"]}, {"Current note"})
        combined = self.client.get(reverse("notes"), {"term": "all", "subject": old.pk, "q": "Old"})
        self.assertEqual(combined.context["note_cards"], [])

    def test_dashboard_deadlines_and_recent_notes_use_current_term(self):
        current = self.make_subject(self.user, "DB101", "fall 2027")
        old = self.make_subject(self.user, "DB102", "Spring 2027")
        due = timezone.make_aware(datetime(2027, 12, 1, 12, 0))
        Assessment.objects.create(subject=current, title="Current deadline", type="quiz", due_at=due)
        Assessment.objects.create(subject=old, title="Old deadline", type="quiz", due_at=due)
        Note.objects.create(user=self.user, subject=current, title="Current note", body="Current")
        Note.objects.create(user=self.user, subject=old, title="Old note", body="Old")
        fixed_now = timezone.make_aware(datetime(2027, 11, 1, 12, 0))
        with patch("planner.dashboard_utils.timezone", SimpleNamespace(now=lambda: fixed_now, localtime=timezone.localtime)):
            response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.assertEqual([item["title"] for item in response.context["upcoming_deadlines"]["items"]], ["Current deadline"])
        self.assertEqual([item["title"] for item in response.context["recent_notes"]], ["Current note"])


@override_settings(CURRENT_TERM="Fall 2027")
class NoteKeepTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="keep-owner", password="pass123")
        self.other_user = get_user_model().objects.create_user(username="keep-other", password="pass123")
        self.subject = self.make_subject(self.owner, "KEEP101", "Fall 2027")
        self.other_subject = self.make_subject(self.owner, "KEEP102", "Fall 2027")
        self.foreign_subject = self.make_subject(self.other_user, "PRIV101", "Fall 2027")
        self.lecture = Lecture.objects.create(subject=self.subject, day_of_week="mon", start_time=time(9), end_time=time(10))
        self.other_lecture = Lecture.objects.create(subject=self.other_subject, day_of_week="tue", start_time=time(10), end_time=time(11))
        self.note = Note.objects.create(user=self.owner, subject=self.subject, lecture=self.lecture, title="Quick title", body="Arabic and English note")
        self.client.force_login(self.owner)

    def make_subject(self, user, code, term):
        course = Course.objects.create(code=code, name=f"Subject {code}", credits=3)
        return Subject.objects.create(user=user, course=course, term=term)

    def edit_payload(self, **updates):
        payload = {
            "subject": self.subject.pk,
            "lecture": self.lecture.pk,
            "title": self.note.title,
            "body": self.note.body,
            "next": reverse("notes"),
        }
        payload.update(updates)
        return payload

    def test_empty_notes_page_keeps_add_trigger_dialog_container_and_script(self):
        self.note.delete()

        response = self.client.get(reverse("notes"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No notes in the current semester yet")
        self.assertContains(response, 'data-note-dialog')
        self.assertContains(response, 'id="note-add-dialog"')
        self.assertContains(response, 'id="note-add-content"')
        self.assertContains(response, '/static/planner/js/note_dialog.js')

    def test_note_cards_use_subject_heading_and_have_no_edit_action(self):
        response = self.client.get(reverse("notes"))
        self.assertContains(response, 'data-card-subject>Subject KEEP101</h2>')
        self.assertContains(response, 'role="button" tabindex="0"')
        self.assertContains(response, 'dir="auto" data-card-body')
        self.assertContains(response, 'data-card-title>Quick title</p>')
        self.assertContains(response, 'data-note-delete-trigger aria-label="Delete note')
        self.assertNotContains(response, ">Edit<")
        self.assertNotContains(response, "Edit note")
        self.assertRedirects(self.client.get(reverse("note_edit", args=[self.note.pk])), reverse("notes"))

    def test_ajax_edit_updates_only_for_owner_and_returns_note_metadata(self):
        response = self.client.post(
            reverse("note_edit", args=[self.note.pk]),
            self.edit_payload(body="Updated in the Keep popup", title="Updated title"),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["subject"]["name"], self.subject.course.name)
        self.assertEqual(response.json()["lecture"]["id"], self.lecture.pk)
        self.note.refresh_from_db()
        self.assertEqual((self.note.title, self.note.body), ("Updated title", "Updated in the Keep popup"))

        foreign_note = Note.objects.create(user=self.other_user, subject=self.foreign_subject, body="Private")
        self.assertEqual(self.client.post(reverse("note_edit", args=[foreign_note.pk]), self.edit_payload(), HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code, 404)

    def test_unchanged_update_is_harmless_and_empty_body_keeps_old_text(self):
        original_updated_at = self.note.updated_at
        unchanged = self.client.post(
            reverse("note_edit", args=[self.note.pk]), self.edit_payload(),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(unchanged.status_code, 200)
        self.assertTrue(unchanged.json()["ok"])
        self.note.refresh_from_db()
        self.assertEqual(self.note.updated_at, original_updated_at)

        empty = self.client.post(
            reverse("note_edit", args=[self.note.pk]), self.edit_payload(body=""),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(empty.status_code, 422)
        self.assertContains(empty, "This field is required.", status_code=422)
        self.note.refresh_from_db()
        self.assertEqual(self.note.body, "Arabic and English note")

    def test_move_updates_subject_and_lecture_and_rejects_mismatched_or_foreign_choices(self):
        moved = self.client.post(
            reverse("note_edit", args=[self.note.pk]),
            self.edit_payload(subject=self.other_subject.pk, lecture=self.other_lecture.pk),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.json()["subject"]["id"], self.other_subject.pk)
        self.assertEqual(moved.json()["lecture"]["id"], self.other_lecture.pk)
        self.note.refresh_from_db()
        self.assertEqual((self.note.subject_id, self.note.lecture_id), (self.other_subject.pk, self.other_lecture.pk))

        mismatch = self.client.post(
            reverse("note_edit", args=[self.note.pk]),
            self.edit_payload(subject=self.subject.pk, lecture=self.other_lecture.pk),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(mismatch.status_code, 422)
        foreign_choice = self.client.post(
            reverse("note_edit", args=[self.note.pk]),
            self.edit_payload(subject=self.foreign_subject.pk, lecture=""),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(foreign_choice.status_code, 422)
        foreign_note = Note.objects.create(user=self.other_user, subject=self.foreign_subject, body="Private")
        self.assertEqual(self.client.post(reverse("note_edit", args=[foreign_note.pk]), self.edit_payload(), HTTP_X_REQUESTED_WITH="XMLHttpRequest").status_code, 404)

    def test_owner_delete_endpoint_remains_post_only_and_private(self):
        self.assertEqual(self.client.get(reverse("note_delete", args=[self.note.pk])).status_code, 405)
        foreign_note = Note.objects.create(user=self.other_user, subject=self.foreign_subject, body="Private")
        self.assertEqual(self.client.post(reverse("note_delete", args=[foreign_note.pk])).status_code, 404)
        self.assertTrue(Note.objects.filter(pk=foreign_note.pk).exists())


@override_settings(CURRENT_TERM="Fall 2027", PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class GeneralNoteTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.user = users.create_user(username="general-owner", password="pass123")
        self.other_user = users.create_user(username="general-other", password="pass123")
        self.subject = self.make_subject(self.user, "GEN101", "Fall 2027")
        self.second_subject = self.make_subject(self.user, "GEN102", "fall 2027")
        self.old_subject = self.make_subject(self.user, "GENOLD", "Spring 2027")
        self.foreign_subject = self.make_subject(self.other_user, "GENPRIV", "Fall 2027")
        self.lecture = Lecture.objects.create(subject=self.subject, day_of_week="mon", start_time=time(9), end_time=time(10))
        self.client.force_login(self.user)

    def make_subject(self, user, code, term):
        course = Course.objects.create(code=code, name=f"Subject {code}", credits=3)
        return Subject.objects.create(user=user, course=course, term=term)

    def make_note(self, **kwargs):
        return Note.objects.create(**{"user": self.user, "body": "General body", **kwargs})

    def payload(self, **kwargs):
        return {"subject": "", "lecture": "", "title": "General title", "body": "General body", **kwargs}

    def ajax_post(self, url, data):
        return self.client.post(url, data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def bodies(self, **query):
        response = self.client.get(reverse("notes"), query)
        self.assertEqual(response.status_code, 200)
        return {card["note"].body for card in response.context["note_cards"]}

    def test_create_ignores_a_posted_user(self):
        response = self.client.post(reverse("note_add"), self.payload(user=self.other_user.pk))
        self.assertRedirects(response, reverse("notes"))
        note = Note.objects.get()
        self.assertEqual((note.user, note.subject, note.lecture), (self.user, None, None))

    def test_edit_keeps_note_general_and_ignores_a_posted_user(self):
        note = self.make_note()
        response = self.ajax_post(reverse("note_edit", args=[note.pk]), self.payload(body="Edited", user=self.other_user.pk))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["subject"], {"id": None, "name": "General note", "code": "", "term": ""})
        note.refresh_from_db()
        self.assertEqual((note.body, note.user, note.subject), ("Edited", self.user, None))

    def test_delete_general_note(self):
        note = self.make_note()
        self.assertRedirects(self.client.post(reverse("note_delete", args=[note.pk])), reverse("notes"))
        self.assertFalse(Note.objects.exists())

    def test_move_between_general_and_subject(self):
        note = self.make_note(subject=self.subject, lecture=self.lecture)
        url = reverse("note_edit", args=[note.pk])
        self.assertEqual(self.ajax_post(url, self.payload()).status_code, 200)
        note.refresh_from_db()
        self.assertEqual((note.subject, note.lecture), (None, None))
        response = self.ajax_post(url, self.payload(subject=self.subject.pk, lecture=self.lecture.pk))
        self.assertEqual(response.json()["subject"]["id"], self.subject.pk)
        note.refresh_from_db()
        self.assertEqual((note.subject, note.lecture), (self.subject, self.lecture))

    def test_server_rejects_invalid_subject_and_lecture_combinations(self):
        note = self.make_note()
        foreign_lecture = Lecture.objects.create(subject=self.foreign_subject, day_of_week="tue", start_time=time(9), end_time=time(10))
        cases = [
            ("lecture", self.payload(lecture=self.lecture.pk)),
            ("lecture", self.payload(subject=self.second_subject.pk, lecture=self.lecture.pk)),
            ("lecture", self.payload(lecture=foreign_lecture.pk)),
            ("subject", self.payload(subject=self.foreign_subject.pk)),
        ]
        for url in (reverse("note_add"), reverse("note_edit", args=[note.pk])):
            for field, data in cases:
                with self.subTest(url=url, data=data):
                    response = self.ajax_post(url, data)
                    self.assertEqual(response.status_code, 422)
                    self.assertIn(field, response.context["form"].errors)
        self.assertEqual(Note.objects.count(), 1)
        note.refresh_from_db()
        self.assertEqual((note.subject, note.lecture), (None, None))

    def test_form_offers_general_first_but_a_locked_subject_stays_required(self):
        self.assertEqual(list(NoteForm(user=self.user).fields["subject"].choices)[0], ("", "General note (no subject)"))
        response = self.ajax_post(f"{reverse('note_add')}?subject={self.subject.pk}", self.payload())
        self.assertEqual(response.status_code, 422)
        self.assertIn("subject", response.context["form"].errors)
        self.assertFalse(Note.objects.exists())

    def test_filter_all_subjects_and_search(self):
        self.make_note(body="General one")
        self.make_note(body="Subject one", subject=self.subject)
        self.make_note(body="Old one", subject=self.old_subject)
        self.make_note(body="Secret one", user=self.other_user)
        self.assertEqual(self.bodies(), {"General one", "Subject one"})
        self.assertEqual(self.bodies(subject="general"), {"General one"})
        self.assertEqual(self.bodies(subject="general", lecture=self.lecture.pk), {"General one"})
        self.assertEqual(self.bodies(subject=self.subject.pk), {"Subject one"})
        self.assertEqual(self.bodies(q="general"), {"General one"})
        with override_settings(CURRENT_TERM="Spring 2027"):
            self.assertEqual(self.bodies(), {"General one", "Old one"})

    def test_general_card_shows_its_title_instead_of_a_subject_heading(self):
        hidden_heading = "data-card-subject hidden>"
        note = self.make_note(subject=self.subject, title="My title")
        self.assertNotContains(self.client.get(reverse("notes")), hidden_heading)
        note.subject = None
        note.save()
        response = self.client.get(reverse("notes"), {"subject": "general"})
        self.assertContains(response, hidden_heading)
        self.assertContains(response, "data-card-title>My title</p>")
        self.assertNotContains(response, ">General</span>")
        self.assertContains(response, '<option value="general" selected>General notes</option>', html=True)
        self.assertContains(response, 'data-note-subject-id=""')

    def test_student_without_subjects_can_add_notes(self):
        self.client.force_login(get_user_model().objects.create_user(username="general-new", password="pass123"))
        self.assertContains(self.client.get(reverse("notes")), "data-note-dialog")
        self.assertRedirects(self.client.post(reverse("note_add"), self.payload()), reverse("notes"))
        self.assertEqual(self.bodies(), {"General body"})

    def test_another_users_general_note_is_hidden_and_returns_404(self):
        note = self.make_note(user=self.other_user, body="Secret")
        edit_url = reverse("note_edit", args=[note.pk])
        self.assertEqual(self.client.get(edit_url).status_code, 404)
        self.assertEqual(self.ajax_post(edit_url, self.payload()).status_code, 404)
        self.assertEqual(self.client.post(reverse("note_delete", args=[note.pk])).status_code, 404)
        self.assertEqual(self.bodies(), set())
        self.assertEqual(self.client.get(reverse("dashboard")).context["recent_notes"], [])
        note.refresh_from_db()
        self.assertEqual(note.body, "Secret")

    def test_dashboard_subject_page_export_and_counts(self):
        self.make_note(body="General one")
        self.make_note(body="Secret one", user=self.other_user)
        recent = self.client.get(reverse("dashboard")).context["recent_notes"]
        self.assertEqual([item["subject"] for item in recent], ["General note"])
        detail = self.client.get(reverse("subject_detail", args=[self.subject.pk]))
        self.assertEqual(detail.context["subject_notes"], [])
        self.assertEqual(self.client.get(reverse("settings")).context["account_counts"]["notes"], 1)
        exported = build_user_export(self.user)["notes"]
        self.assertEqual([(item["body"], item["subject_id"]) for item in exported], [("General one", None)])

    def test_deleting_a_subject_keeps_general_notes(self):
        general = self.make_note()
        self.make_note(subject=self.subject)
        self.subject.delete()
        self.assertEqual(list(Note.objects.all()), [general])

    def test_admin_handles_general_notes_and_rejects_a_lecture_without_subject(self):
        note = self.make_note(title="Admin general")
        self.client.force_login(get_user_model().objects.create_superuser(username="general-admin", password="pass123"))
        self.assertContains(self.client.get(reverse("admin:planner_note_changelist")), "Admin general")
        change_url = reverse("admin:planner_note_change", args=[note.pk])
        self.assertEqual(self.client.get(change_url).status_code, 200)
        data = {"user": self.user.pk, "subject": "", "lecture": self.lecture.pk, "title": "", "body": "Changed"}
        self.assertContains(self.client.post(change_url, data), "Choose a subject before choosing a lecture.")
        self.assertEqual(self.client.post(change_url, {**data, "lecture": ""}).status_code, 302)


class GeneralNoteMigrationTests(TransactionTestCase):
    def migrate(self, name):
        executor = MigrationExecutor(connection)
        executor.migrate([("planner", name)])
        return MigrationExecutor(connection).loader.project_state([("planner", name)]).apps

    def setUp(self):
        latest = MigrationExecutor(connection).loader.graph.leaf_nodes()
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(latest))

    def test_existing_notes_keep_every_value_and_general_notes_become_possible(self):
        apps = self.migrate("0013_semesterconfig")
        course = apps.get_model("planner", "Course").objects.create(code="MIG101", name="Migration", credits=3)
        OldNote = apps.get_model("planner", "Note")
        for username in ("migration-a", "migration-b"):
            user = apps.get_model("auth", "User").objects.create(username=username)
            subject = apps.get_model("planner", "Subject").objects.create(user=user, course=course, term="Fall 2027")
            lecture = apps.get_model("planner", "Lecture").objects.create(
                subject=subject, day_of_week="mon", start_time=time(9), end_time=time(10),
            )
            OldNote.objects.create(user=user, subject=subject, lecture=lecture, title=username, body="With lecture")
            OldNote.objects.create(user=user, subject=subject, title=username, body="Without lecture")
        before = list(OldNote.objects.order_by("pk").values())
        self.assertEqual(len(before), 4)

        NewNote = self.migrate("0014_note_subject_optional").get_model("planner", "Note")

        self.assertEqual(list(NewNote.objects.order_by("pk").values()), before)
        for note in NewNote.objects.select_related("subject"):
            self.assertEqual(note.user_id, note.subject.user_id)
        general = NewNote.objects.create(user_id=before[0]["user_id"], body="General")
        self.assertIsNone(general.subject_id)


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2026")
class ReminderTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username="reminder-owner", password="test-pass-123")
        self.other_user = user_model.objects.create_user(username="reminder-other", password="test-pass-123")
        # Monday 14 December 2026, 09:40 in Cairo.
        self.now = timezone.make_aware(datetime(2026, 12, 14, 9, 40))
        self.subject = Subject.objects.create(
            user=self.user, course=Course.objects.create(code="REM101", name="Reminder Science", credits=3), term="Fall 2026",
        )
        self.url = reverse("reminders_due")
        self.client.force_login(self.user)

    def lecture(self, subject=None, day="mon", start=10, minutes=30, room="R1"):
        return Lecture.objects.create(
            subject=subject or self.subject, day_of_week=day, start_time=time(start), end_time=time(start + 1),
            room=room, remind_before_minutes=minutes,
        )

    def assessment(self, due_in, minutes=60, subject=None, **kwargs):
        values = {
            "subject": subject or self.subject, "title": "Reminder quiz", "type": Assessment.Type.QUIZ,
            "due_at": self.now + due_in, "remind_before_minutes": minutes,
        }
        values.update(kwargs)
        return Assessment.objects.create(**values)

    def keys(self, now=None):
        return [reminder["key"] for reminder in due_reminders(self.user, now=now or self.now)]

    def test_login_required(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")

    def test_next_lecture_start_finds_today_then_next_week(self):
        lecture = self.lecture(start=10)
        self.assertEqual(next_lecture_start(lecture, self.now), timezone.make_aware(datetime(2026, 12, 14, 10)))
        after_start = timezone.make_aware(datetime(2026, 12, 14, 10, 30))
        self.assertEqual(next_lecture_start(lecture, after_start), timezone.make_aware(datetime(2026, 12, 21, 10)))

    def test_lecture_reminder_only_inside_its_window(self):
        lecture = self.lecture(start=10, minutes=30)
        self.assertEqual(self.keys(timezone.make_aware(datetime(2026, 12, 14, 9, 29))), [])
        self.assertEqual(len(self.keys(timezone.make_aware(datetime(2026, 12, 14, 9, 30)))), 1)
        self.assertEqual(self.keys(), [f"lecture-{lecture.pk}-2026-12-14T10:00:00+02:00"])
        self.assertEqual(self.keys(timezone.make_aware(datetime(2026, 12, 14, 10, 0))), [])

    def test_one_day_before_reminder_for_tomorrows_lecture(self):
        lecture = self.lecture(day="tue", start=9, minutes=1440)
        self.assertEqual(self.keys(), [f"lecture-{lecture.pk}-2026-12-15T09:00:00+02:00"])

    def test_lectures_without_reminder_other_term_or_other_user_are_hidden(self):
        self.lecture(start=10, minutes=None)
        old_subject = Subject.objects.create(
            user=self.user, course=Course.objects.create(code="OLD9", name="Old", credits=3), term="Spring 2026",
        )
        self.lecture(subject=old_subject, start=10)
        foreign_subject = Subject.objects.create(
            user=self.other_user, course=Course.objects.create(code="PRIV9", name="Private", credits=3), term="Fall 2026",
        )
        self.lecture(subject=foreign_subject, start=10)
        self.assertEqual(self.keys(), [])

    def test_mixed_case_current_term_still_reminds(self):
        subject = Subject.objects.create(
            user=self.user, course=Course.objects.create(code="CASE1", name="Case", credits=3), term="fall 2026",
        )
        lecture = self.lecture(subject=subject, start=10)
        self.assertEqual(len(self.keys()), 1)
        self.assertIn(f"lecture-{lecture.pk}-", self.keys()[0])

    def test_assessment_reminder_only_while_pending_and_inside_window(self):
        due_soon = self.assessment(timedelta(minutes=45), minutes=60, title="Due soon")
        self.assessment(timedelta(hours=3), minutes=60, title="Too early")
        self.assessment(timedelta(minutes=45), minutes=None, title="No reminder")
        self.assessment(timedelta(minutes=45), status=Assessment.Status.DONE, title="Done")
        self.assessment(-timedelta(minutes=5), title="Overdue")
        self.assertEqual(self.keys(), [f"assessment-{due_soon.pk}-2026-12-14T10:25:00+02:00"])

    def test_other_users_assessments_are_hidden(self):
        foreign_subject = Subject.objects.create(
            user=self.other_user, course=Course.objects.create(code="PRIV8", name="Private", credits=3), term="Fall 2026",
        )
        self.assessment(timedelta(minutes=10), subject=foreign_subject)
        self.assertEqual(self.keys(), [])

    def test_endpoint_returns_json_sorted_by_start(self):
        self.assessment(timedelta(minutes=50), minutes=60, title="Later quiz")
        self.lecture(start=10, minutes=30, room="Hall 3")
        with patch("planner.reminder_utils.timezone.now", return_value=self.now):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        reminders = response.json()["reminders"]
        self.assertEqual([reminder["title"] for reminder in reminders], ["Lecture: Reminder Science", "Quiz: Later quiz"])
        self.assertEqual(reminders[0]["body"], "Starts Mon, Dec 14 · 10:00 AM · Hall 3")
        self.assertEqual(reminders[0]["url"], reverse("schedule"))
        self.assertEqual(reminders[1]["url"], reverse("assessments"))

    def test_pages_load_reminder_script_and_settings_has_permission_button(self):
        response = self.client.get(reverse("settings"))
        self.assertContains(response, "planner/js/reminders.js")
        self.assertContains(response, f'data-reminders-url="{self.url}"')
        self.assertContains(response, "data-enable-notifications")
        self.assertContains(self.client.get(reverse("dashboard")), "planner/js/reminders.js")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class SelectMenuTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="menu-owner", password="pass123")
        self.client.force_login(self.user)

    def test_shared_script_is_loaded_once_on_every_page_with_a_select(self):
        for name in ("todo", "notes", "assignments", "schedule", "gpa", "subjects", "note_add", "exam_add", "lecture_add", "assessment_add"):
            with self.subTest(page=name):
                self.assertContains(self.client.get(reverse(name)), "planner/js/select_menu.js", count=1)

    def test_old_pickers_are_gone_and_real_selects_remain(self):
        todo = self.client.get(reverse("todo"))
        self.assertNotContains(todo, "priority-menu")
        self.assertContains(todo, '<select class="task-priority-select" name="priority" aria-label="Priority">')
        self.assertContains(todo, '<option value="medium" selected>Medium</option>', html=True)
        exam = self.client.get(reverse("exam_add"))
        self.assertNotContains(exam, "data-reminder-picker")
        self.assertContains(exam, '<select name="remind_before_minutes"')


class UserTextDirectionTests(TestCase):
    MIXED = "نقسم ال gpa ل سكشنز على حسب التيرم"

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="direction-owner", password="pass123")
        self.client.force_login(self.user)
        course = Course.objects.create(code="DIR101", name="Direction course", credits=3)
        self.subject = Subject.objects.create(user=self.user, course=course, term=current_term(), instructor=self.MIXED)
        self.task = Task.objects.create(user=self.user, title=self.MIXED)
        self.note = Note.objects.create(user=self.user, subject=self.subject, title=self.MIXED, body="سطر عربي\nEnglish line")
        self.assessment = Assessment.objects.create(
            subject=self.subject, title=self.MIXED, short_note="مذكرة short", type=Assessment.Type.QUIZ,
            due_at=timezone.now() + timedelta(days=1),
        )
        self.lecture = Lecture.objects.create(
            subject=self.subject, day_of_week="mon", start_time=time(9), end_time=time(10), room="قاعة B2",
        )

    def test_task_title_has_its_own_direction(self):
        self.assertContains(self.client.get(reverse("todo")), f'<strong class="todo-title user-text" dir="auto">{self.MIXED}</strong>')

    def test_note_title_and_body_have_their_own_direction(self):
        for url in (reverse("notes"), reverse("subject_detail", args=[self.subject.pk])):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, f'<p class="note-card-title" dir="auto" data-card-title>{self.MIXED}</p>')
                self.assertRegex(response.content.decode(), r'user-text is-multiline" dir="auto" data-card-body>سطر عربي\nEnglish line</div>')

    def test_dashboard_isolates_user_text(self):
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, f'<span class="item-title user-text" dir="auto">{self.MIXED}</span>', count=2)
        self.assertContains(response, "· <bdi>مذكرة short</bdi>")
        self.assertContains(response, '<h1 class="user-text" dir="auto">')
        self.assertContains(response, 'dir="auto">سطر عربي<br>English line</div>')

    def test_rooms_doctor_names_and_assessments_are_isolated(self):
        self.assertContains(self.client.get(reverse("schedule")), "<bdi>قاعة B2</bdi>")
        self.assertContains(self.client.get(reverse("subjects")), f'<dd class="user-text" dir="auto">{self.MIXED}</dd>')
        assignments = self.client.get(reverse("assignments"))
        self.assertContains(assignments, f'<strong class="assessment-title user-text" dir="auto">{self.MIXED}</strong>')
        self.assertContains(assignments, '<p class="assessment-note user-text" dir="auto"')

    def test_free_text_inputs_follow_what_is_typed(self):
        pages = {
            reverse("todo"): ("title",),
            reverse("task_edit", args=[self.task.pk]): ("title",),
            reverse("note_add"): ("title", "body"),
            reverse("assessment_edit", args=[self.assessment.pk]): ("title", "short_note"),
            reverse("lecture_edit", args=[self.lecture.pk]): ("room",),
            reverse("exam_add"): ("room",),
            reverse("subject_edit", args=[self.subject.pk]): ("instructor",),
            reverse("settings"): ("first_name", "last_name"),
            reverse("notes"): ("q",),
            reverse("subjects"): ("q",),
            reverse("gpa") + "?mode=all": ("label",),
        }
        for url, names in pages.items():
            html = self.client.get(url).content.decode()
            for name in names:
                with self.subTest(url=url, field=name):
                    self.assertRegex(html, rf'<(?:input|textarea)(?=[^>]*\bname="{name}")(?=[^>]*\bdir="auto")[^>]*>')

    def test_page_dates_and_codes_keep_the_site_direction(self):
        html = self.client.get(reverse("assignments")).content.decode()
        self.assertNotRegex(html, r"<(?:html|body|main)[^>]*\bdir=")
        self.assertNotRegex(html, r'<span class="assessment-(?:due|subject-pill)[^>]*\bdir=')
        code = self.client.get(reverse("settings")).content.decode()
        self.assertNotRegex(code, r'<input(?=[^>]*\bname="code")[^>]*\bdir=')

    def test_reminders_send_user_text_separately(self):
        now = timezone.now()
        Task.objects.filter(pk=self.task.pk).update(due_at=now + timedelta(minutes=5), remind_before_minutes=10)
        reminder = next(item for item in due_reminders(self.user, now) if item["kind"] == "Task")
        self.assertEqual((reminder["name"], reminder["title"]), (self.MIXED, f"Task: {self.MIXED}"))


@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], TIME_ZONE="Africa/Cairo", CURRENT_TERM="Fall 2026",
)
@override_settings(SESSION_COOKIE_AGE=LONG_SESSION)
class GreetingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="greeting-owner", password="pass123", first_name="Mona")
        self.subject = self.make_subject(self.user)
        self.client.force_login(self.user)

    def make_subject(self, user, term="Fall 2026"):
        course, _ = Course.objects.get_or_create(code="GRT101", name="Greeting course", defaults={"credits": 3})
        return Subject.objects.create(user=user, course=course, term=term)

    def at(self, hour, minute=0, day=14):
        """Local time in December 2026; the 14th is a Monday."""
        return timezone.make_aware(datetime(2026, 12, day, hour, minute))

    def lines(self, now):
        return greetings.greeting_lines(self.user, now)

    def add_assessment(self, due_at, subject=None, **values):
        return Assessment.objects.create(
            subject=subject or self.subject, title="Work", type=Assessment.Type.QUIZ, due_at=due_at, **values,
        )

    def add_lecture(self, day, subject=None):
        return Lecture.objects.create(subject=subject or self.subject, day_of_week=day, start_time=time(9), end_time=time(10))

    def visit(self, now, choice=None):
        with patch("django.utils.timezone.now", return_value=now), \
             patch("planner.greetings.random.choice", side_effect=choice or (lambda lines: lines[0])):
            return self.client.get(reverse("dashboard"))

    def test_every_time_boundary_including_midnight(self):
        boundaries = [
            ((0, 0), greetings.NIGHT), ((0, 59), greetings.NIGHT),
            ((1, 0), greetings.LATE_NIGHT), ((4, 59), greetings.LATE_NIGHT),
            ((5, 0), greetings.EARLY_MORNING), ((7, 59), greetings.EARLY_MORNING),
            ((8, 0), greetings.MORNING), ((11, 59), greetings.MORNING),
            ((12, 0), greetings.AFTERNOON), ((16, 59), greetings.AFTERNOON),
            ((17, 0), greetings.EVENING), ((20, 59), greetings.EVENING),
            ((21, 0), greetings.NIGHT), ((23, 59), greetings.NIGHT),
        ]
        for (hour, minute), slot in boundaries:
            with self.subTest(time=f"{hour:02d}:{minute:02d}"):
                extra = greetings.ANY_TIME + (greetings.ANY_TIME_DAYTIME if 5 <= hour < 17 else [])
                self.assertEqual(self.lines(self.at(hour, minute)), slot + extra)

    def test_time_is_cairo_time_not_utc(self):
        # 22:30 UTC is 00:30 in Cairo in winter; 23:00 UTC is 01:00.
        for utc_hour, utc_minute, slot in ((22, 30, greetings.NIGHT), (23, 0, greetings.LATE_NIGHT), (6, 0, greetings.MORNING)):
            now = datetime(2026, 12, 14, utc_hour, utc_minute, tzinfo=dt_timezone.utc)
            with self.subTest(utc=utc_hour):
                response = self.visit(now)
                self.assertContains(response, slot[0].split("{")[0].strip())

    def test_priority_due_today_then_tomorrow_then_no_lectures_then_time(self):
        self.add_lecture("tue")
        now = self.at(10)
        self.assertEqual(self.lines(now), greetings.NO_LECTURES_TODAY)
        tomorrow = self.add_assessment(self.at(0, 0, day=15))
        self.assertEqual(self.lines(now), greetings.DUE_TOMORROW)
        today = self.add_assessment(self.at(23, 59))
        self.assertEqual(self.lines(now), greetings.DUE_TODAY)
        Assessment.objects.filter(pk__in=[today.pk, tomorrow.pk]).update(status=Assessment.Status.DONE)
        self.assertEqual(self.lines(now), greetings.NO_LECTURES_TODAY)
        self.add_lecture("mon")
        self.assertEqual(self.lines(now)[:len(greetings.MORNING)], greetings.MORNING)

    def test_an_assessment_whose_time_has_passed_is_not_due_today(self):
        self.add_assessment(self.at(10))
        self.assertEqual(self.lines(self.at(9, 59)), greetings.DUE_TODAY)
        self.assertNotIn(greetings.DUE_TODAY[0], self.lines(self.at(14)))

    def test_no_lectures_line_hours_and_students_without_any_lectures(self):
        self.assertNotEqual(self.lines(self.at(10)), greetings.NO_LECTURES_TODAY)
        self.add_lecture("tue")
        for hour, minute, shown in ((7, 59, False), (8, 0, True), (16, 59, True), (17, 0, False)):
            with self.subTest(time=f"{hour:02d}:{minute:02d}"):
                self.assertEqual(self.lines(self.at(hour, minute)) == greetings.NO_LECTURES_TODAY, shown)

    def test_surprise_quiz_line_only_in_daytime(self):
        line = greetings.ANY_TIME_DAYTIME[0]
        for hour, minute, shown in ((4, 59, False), (5, 0, True), (16, 59, True), (17, 0, False), (0, 0, False)):
            with self.subTest(time=f"{hour:02d}:{minute:02d}"):
                self.assertEqual(line in self.lines(self.at(hour, minute)), shown)

    def test_deadline_soon_line_needs_a_pending_assessment_within_three_days(self):
        line = greetings.ANY_TIME_DEADLINE_SOON[0]
        now = self.at(18)
        self.assertNotIn(line, self.lines(now))
        item = self.add_assessment(now + timedelta(days=3))
        self.assertIn(line, self.lines(now))
        Assessment.objects.filter(pk=item.pk).update(due_at=now + timedelta(days=3, minutes=1))
        self.assertNotIn(line, self.lines(now))
        Assessment.objects.filter(pk=item.pk).update(due_at=now + timedelta(days=2), status=Assessment.Status.DONE)
        self.assertNotIn(line, self.lines(now))

    def test_same_line_is_never_shown_twice_in_a_row(self):
        previous = None
        offered = []

        def choose(lines):
            offered.append(list(lines))
            return lines[0]

        for _ in range(6):
            self.visit(self.at(18), choose)
            shown = self.client.session[greetings.SESSION_KEY]
            self.assertNotEqual(shown, previous)
            self.assertNotIn(previous, offered[-1])
            previous = shown

    def test_name_falls_back_to_username_and_is_escaped(self):
        good_morning = lambda lines: "Good morning, {name}"
        self.assertContains(self.visit(self.at(9), good_morning), '<h1 class="user-text" dir="auto">Good morning, <bdi>Mona</bdi></h1>')
        for first_name, expected in (("", "greeting-owner"), ("   ", "greeting-owner"), ("<b>{x}</b>", "&lt;b&gt;{x}&lt;/b&gt;")):
            with self.subTest(first_name=first_name):
                get_user_model().objects.filter(pk=self.user.pk).update(first_name=first_name)
                self.client.session.flush()
                self.client.force_login(self.user)
                self.assertContains(self.visit(self.at(9), good_morning), f"Good morning, <bdi>{expected}</bdi></h1>")

    def test_other_users_and_other_terms_do_not_change_the_greeting(self):
        other = get_user_model().objects.create_user(username="greeting-other")
        for subject in (self.make_subject(other), self.make_subject(self.user, term="Spring 2026")):
            self.add_assessment(self.at(20), subject=subject)
            self.add_lecture("tue", subject=subject)
        self.assertEqual(self.lines(self.at(10)), greetings.MORNING + greetings.ANY_TIME + greetings.ANY_TIME_DAYTIME)

    def test_every_line_can_be_formatted(self):
        slots = [lines for _, lines in greetings.TIME_SLOTS]
        groups = [*slots, greetings.ANY_TIME, greetings.ANY_TIME_DAYTIME, greetings.ANY_TIME_DEADLINE_SOON,
                  greetings.DUE_TODAY, greetings.DUE_TOMORROW, greetings.NO_LECTURES_TODAY]
        for line in (line for group in groups for line in group):
            with self.subTest(line=line):
                self.assertNotIn("{", line.format(name="Mona"))


class DateTimePickerTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="picker-owner", password="pass123")
        self.client.force_login(self.user)

    def test_shared_script_is_loaded_once_and_old_styles_are_gone(self):
        for name in ("todo", "assignments", "schedule", "exam_add", "lecture_add", "assessment_add"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, "planner/js/datetime_picker.js", count=1)
                self.assertNotContains(response, "datetime_picker.css")

    def test_lecture_times_are_native_time_inputs_with_saved_values(self):
        course = Course.objects.create(code="DTP101", name="Picker course", credits=3)
        subject = Subject.objects.create(user=self.user, course=course, term=current_term())
        lecture = Lecture.objects.create(subject=subject, day_of_week="mon", start_time=time(13, 7), end_time=time(14, 30))
        response = self.client.get(reverse("lecture_edit", args=[lecture.pk]))
        self.assertContains(response, '<input type="time" name="start_time" value="13:07"')
        self.assertContains(response, '<input type="time" name="end_time" value="14:30"')
        self.assertContains(response, 'data-time-range="Lecture time"')

    def test_other_date_fields_keep_their_native_type(self):
        exam = self.client.get(reverse("exam_add"))
        self.assertContains(exam, 'type="date"', count=1)
        self.assertContains(exam, 'type="time"', count=2)
        self.assertContains(exam, 'data-time-range="Exam time"')
        for name in ("todo", "assessment_add"):
            self.assertContains(self.client.get(reverse(name)), 'type="datetime-local"')

    def test_server_still_rejects_a_lecture_that_ends_before_it_starts(self):
        form = LectureForm({"kind": "lecture", "day_of_week": "mon", "start_time": "10:00", "end_time": "09:00"}, user=self.user)
        self.assertFalse(form.is_valid())
        self.assertIn("end", str(form.errors).lower())


class BrandingTests(TestCase):
    def test_login_and_signup_show_logos_and_favicon(self):
        for name, title in (("login", "Log in"), ("signup", "Sign up")):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "planner/img/unify-icon.png")  # favicon
                self.assertContains(response, "planner/img/unify-wordmark-white.png", count=2)  # navbar and footer
                self.assertContains(response, "planner/img/unify-logo.png")  # card
                self.assertContains(response, "Campus Life, Unified")
                self.assertContains(response, f'aria-current="page">{title}</a>', html=False)
                self.assertNotContains(response, "brand-mark")
                # Footer: About text and a plain feature list, no contact or social links.
                self.assertContains(response, "Unify is a student planner")
                self.assertContains(response, "<li>GPA calculator</li>", html=False)
                for removed in ("Contact Us", "Follow Us", "social-icon", "mailto:", 'href="#help"'):
                    self.assertNotContains(response, removed)

    def test_signed_in_pages_show_sidebar_logo_and_favicon(self):
        user = get_user_model().objects.create_user(username="brand-user", password="test-pass-123")
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "planner/img/unify-mark.png")
        self.assertContains(response, '<span class="brand-name">Uni<span>fy</span></span>', html=False)
        self.assertContains(response, "planner/img/unify-icon.png")

    def test_logo_files_exist(self):
        folder = Path(__file__).resolve().parent / "static" / "planner" / "img"
        for name in ("unify-logo.png", "unify-logo-white.png", "unify-wordmark.png", "unify-wordmark-white.png", "unify-icon.png", "unify-mark.png"):
            with self.subTest(file=name):
                self.assertTrue((folder / name).is_file())


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2027")
class ScheduleCurrentTermTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="schedule-current", password="test-pass-123")
        self.other_user = get_user_model().objects.create_user(username="schedule-other", password="test-pass-123")
        self.client.force_login(self.user)

    def make_subject(self, user, code, term="Fall 2027"):
        course = Course.objects.create(code=code, name=f"Course {code}", credits=3)
        return Subject.objects.create(user=user, course=course, term=term)

    def make_lecture(self, subject, day="sun", start="09:00", end="10:00"):
        return Lecture.objects.create(subject=subject, day_of_week=day, start_time=start, end_time=end)

    def test_no_term_controls_and_term_query_is_ignored(self):
        subject = self.make_subject(self.user, "TERM101", "fall 2027")
        self.make_lecture(subject, start="10:00", end="11:00")
        response = self.client.get(reverse("schedule"), {"term": "Spring 2020"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Course TERM101")
        self.assertNotContains(response, 'name="term"')
        self.assertNotContains(response, "schedule-term-form")
        self.assertNotContains(response, "schedule-current-button")
        self.assertEqual([day["key"] for day in response.context["day_cards"]], SCHEDULE_DAYS)

    def test_friday_and_saturday_rows_are_hidden_but_not_deleted(self):
        subject = self.make_subject(self.user, "DAYS101")
        friday = self.make_lecture(subject, day="fri", start="11:00", end="12:00")
        saturday = self.make_lecture(subject, day="sat", start="11:00", end="12:00")
        sunday = self.make_lecture(subject, day="sun", start="09:00", end="10:00")

        response = self.client.get(reverse("schedule"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual([day["key"] for day in response.context["day_cards"]], SCHEDULE_DAYS)
        self.assertNotContains(response, ">Friday<")
        self.assertNotContains(response, ">Saturday<")
        self.assertEqual(Lecture.objects.filter(pk__in=[friday.pk, saturday.pk]).count(), 2)
        friday.refresh_from_db()
        saturday.refresh_from_db()
        self.assertEqual((friday.day_of_week, saturday.day_of_week), ("fri", "sat"))
        self.assertEqual(response.context["lectures_by_day"]["sun"], [sunday])

    def test_day_select_has_five_options_and_server_rejects_weekend(self):
        subject = self.make_subject(self.user, "FORM101")
        add_page = self.client.get(reverse("lecture_add"))
        self.assertEqual(add_page.status_code, 200)
        self.assertEqual(
            [value for value, _label in add_page.context["form"].fields["day_of_week"].widget.choices],
            SCHEDULE_DAYS,
        )
        self.assertNotContains(add_page, '<option value="fri"')
        self.assertNotContains(add_page, '<option value="sat"')

        payload = {
            "term": "Fall 2027", "subject": subject.pk, "start_time": "09:00",
            "end_time": "10:00", "room": "", "remind_before_minutes": "",
        }
        for day in ("fri", "sat"):
            with self.subTest(day=day):
                response = self.client.post(reverse("lecture_add"), {**payload, "day_of_week": day})
                self.assertEqual(response.status_code, 200)
                self.assertIn("Choose a weekday between Sunday and Thursday.", response.context["form"].errors["day_of_week"])
        self.assertEqual(Lecture.objects.count(), 0)

        weekend = self.make_lecture(subject, day="fri", start="13:00", end="14:00")
        edit_page = self.client.get(reverse("lecture_edit", args=[weekend.pk]))
        self.assertContains(edit_page, "This class is currently on Friday")
        edit_response = self.client.post(reverse("lecture_edit", args=[weekend.pk]), {
            **payload, "day_of_week": "sat",
        })
        self.assertIn("Choose a weekday between Sunday and Thursday.", edit_response.context["form"].errors["day_of_week"])
        weekend.refresh_from_db()
        self.assertEqual(weekend.day_of_week, "fri")

    def test_classes_use_current_term_case_insensitively_only(self):
        current = self.make_subject(self.user, "NOW101", "fall 2027")
        old = self.make_subject(self.user, "OLD101", "Spring 2027")
        self.make_lecture(current, "mon", "09:00", "10:00")
        self.make_lecture(old, "tue", "11:00", "12:00")
        self.make_lecture(self.make_subject(self.other_user, "FOREIGN101"), "wed", "11:00", "12:00")

        response = self.client.get(reverse("schedule"))
        lectures = [lecture for day in response.context["day_cards"] for lecture in day["lectures"]]
        self.assertEqual([lecture.subject.course.code for lecture in lectures], ["NOW101"])

    @patch("planner.views.timezone.localdate", return_value=date(2027, 1, 1))  # Friday
    def test_friday_has_no_highlight_and_does_not_break(self, _localdate):
        self.make_lecture(self.make_subject(self.user, "FRIDAY101"), "sun")
        response = self.client.get(reverse("schedule"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "today-day")

    @patch("planner.views.timezone.localdate", return_value=date(2027, 1, 3))  # Sunday
    def test_sunday_still_highlighted(self, _localdate):
        self.make_lecture(self.make_subject(self.user, "SUNDAY101"), "sun")
        response = self.client.get(reverse("schedule"))
        self.assertContains(response, "today-day")
        self.assertEqual(response.context["today"], "sun")


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], CURRENT_TERM="Fall 2027")
class ExamScheduleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="exam-owner", password="test-pass-123")
        self.other_user = get_user_model().objects.create_user(username="exam-other", password="test-pass-123")
        self.subject = self.make_subject(self.user, "EX101", "EXAM Alpha", "Fall 2027")
        self.legacy = self.make_subject(self.user, "EX102", "EXAM Legacy", "fall 2027")
        self.old = self.make_subject(self.user, "EX103", "EXAM Old", "Spring 2027")
        self.foreign = self.make_subject(self.other_user, "EX104", "EXAM Foreign", "Fall 2027")
        self.client.force_login(self.user)

    def make_subject(self, user, code, name, term):
        return Subject.objects.create(
            user=user, course=Course.objects.create(code=code, name=name, credits=3), term=term,
        )

    def make_exam(self, subject, kind, exam_date, start=None, end=None, room=""):
        return Exam.objects.create(
            subject=subject, kind=kind, date=exam_date,
            start_time=start, end_time=end, room=room,
        )

    def exam_payload(self, subject=None, kind=Exam.Kind.MIDTERM, exam_date="2027-12-14", **extra):
        return {
            "subject": subject.pk if subject else self.subject.pk,
            "kind": kind, "date": exam_date, "start_time": "09:00",
            "end_time": "10:00", "room": "Hall A", **extra,
        }

    def test_three_tabs_render_with_active_tab_and_counts(self):
        self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 14))
        self.make_exam(self.legacy, Exam.Kind.FINAL, date(2027, 12, 20))
        self.make_exam(self.old, Exam.Kind.MIDTERM, date(2027, 12, 21))

        for url, expected_active in (
            (reverse("schedule"), "classes"),
            (reverse("schedule_midterms"), "midterms"),
            (reverse("schedule_finals"), "finals"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["tab"], expected_active)
                self.assertEqual([tab["key"] for tab in response.context["tabs"]], ["classes", "midterms", "finals"])
                active = [tab for tab in response.context["tabs"] if tab["active"]]
                self.assertEqual([tab["key"] for tab in active], [expected_active])
                self.assertContains(response, 'aria-current="page"')
                self.assertContains(response, 'href="/schedule/"')
                self.assertContains(response, 'href="/schedule/midterms/"')
                self.assertContains(response, 'href="/schedule/finals/"')
                self.assertNotContains(response, "schedule-term-form")
                self.assertNotContains(response, 'name="term"')

        midterms = self.client.get(reverse("schedule_midterms"))
        finals = self.client.get(reverse("schedule_finals"))
        self.assertEqual({tab["key"]: tab.get("count") for tab in midterms.context["tabs"]}, {"classes": None, "midterms": 1, "finals": 1})
        self.assertEqual({tab["key"]: tab.get("count") for tab in finals.context["tabs"]}, {"classes": None, "midterms": 1, "finals": 1})
        self.assertEqual([tab["label"] for tab in midterms.context["tabs"]], ["Classes", "Midterms", "Finals"])

    def test_create_edit_delete_are_owner_scoped_and_move_between_tabs(self):
        next_url = reverse("schedule_midterms")
        response = self.client.post(
            reverse("exam_add") + f"?kind=midterm&next={next_url}",
            self.exam_payload(next=next_url),
        )
        self.assertRedirects(response, next_url)
        exam = Exam.objects.get()
        self.assertEqual((exam.subject, exam.kind, exam.room), (self.subject, Exam.Kind.MIDTERM, "Hall A"))

        edit_response = self.client.post(
            reverse("exam_edit", args=[exam.pk]) + f"?next={reverse('schedule_finals')}",
            self.exam_payload(kind=Exam.Kind.FINAL, next=reverse("schedule_finals")),
        )
        self.assertRedirects(edit_response, reverse("schedule_finals"))
        exam.refresh_from_db()
        self.assertEqual(exam.kind, Exam.Kind.FINAL)
        self.assertNotContains(self.client.get(reverse("schedule_midterms")), "EX101")
        finals = self.client.get(reverse("schedule_finals"))
        self.assertContains(finals, "EXAM Alpha")
        self.assertContains(finals, "Final")

        delete_response = self.client.post(
            reverse("exam_delete", args=[exam.pk]), {"next": reverse("schedule_finals")},
        )
        self.assertRedirects(delete_response, reverse("schedule_finals"))
        self.assertEqual(Exam.objects.count(), 0)

        foreign_exam = self.make_exam(self.foreign, Exam.Kind.MIDTERM, date(2027, 12, 14))
        self.assertEqual(self.client.get(reverse("exam_edit", args=[foreign_exam.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("exam_edit", args=[foreign_exam.pk]), {}).status_code, 404)
        self.assertEqual(self.client.post(reverse("exam_delete", args=[foreign_exam.pk])).status_code, 404)

    def test_foreign_and_other_term_subjects_are_rejected(self):
        for subject in (self.foreign, self.old):
            with self.subTest(subject=subject.code):
                response = self.client.post(reverse("exam_add"), self.exam_payload(subject=subject))
                self.assertEqual(response.status_code, 200)
                self.assertIn("subject", response.context["form"].errors)
        self.assertEqual(Exam.objects.count(), 0)
        form = ExamForm(user=self.user)
        self.assertEqual(
            set(form.fields["subject"].queryset.values_list("pk", flat=True)),
            {self.subject.pk, self.legacy.pk},
        )
        self.assertNotIn(self.old.pk, form.fields["subject"].queryset.values_list("pk", flat=True))
        self.assertNotIn(self.foreign.pk, form.fields["subject"].queryset.values_list("pk", flat=True))

    def test_invalid_kind_and_end_before_start_are_rejected(self):
        bad_kind = self.client.post(reverse("exam_add"), self.exam_payload(kind="quiz"))
        self.assertIn("kind", bad_kind.context["form"].errors)
        bad_times = self.client.post(reverse("exam_add"), self.exam_payload(
            start_time="11:00", end_time="10:00",
        ))
        self.assertIn("End time must be after the start time", bad_times.context["form"].errors["end_time"])
        self.assertEqual(Exam.objects.count(), 0)

    def test_tabs_show_only_current_term_of_their_own_kind(self):
        current_midterm = self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 14))
        legacy_final = self.make_exam(self.legacy, Exam.Kind.FINAL, date(2027, 12, 20))
        self.make_exam(self.old, Exam.Kind.MIDTERM, date(2027, 12, 21))
        self.make_exam(self.foreign, Exam.Kind.MIDTERM, date(2027, 12, 22))

        midterms = self.client.get(reverse("schedule_midterms"))
        midterm_items = [item for week in midterms.context["exam_weeks"] for day in week["days"] for item in day["items"]]
        midterm_items += [extra["item"] for week in midterms.context["exam_weeks"] for extra in week["weekend_extras"]]
        self.assertEqual([item["exam"] for item in midterm_items], [current_midterm])
        self.assertContains(midterms, "EXAM Alpha")
        self.assertNotContains(midterms, "EXAM Legacy")
        self.assertNotContains(midterms, "EXAM Old")
        self.assertNotContains(midterms, "EXAM Foreign")

        finals = self.client.get(reverse("schedule_finals"))
        final_items = [item for week in finals.context["exam_weeks"] for day in week["days"] for item in day["items"]]
        final_items += [extra["item"] for week in finals.context["exam_weeks"] for extra in week["weekend_extras"]]
        self.assertEqual([item["exam"] for item in final_items], [legacy_final])
        self.assertContains(finals, "EXAM Legacy")
        self.assertNotContains(finals, "EXAM Alpha")
        self.assertNotContains(finals, "EXAM Old")

    def test_helper_countdown_gap_sorting_single_and_empty(self):
        today = date(2027, 12, 10)
        exams = [
            Exam(date=date(2027, 12, 22), kind=Exam.Kind.MIDTERM),
            Exam(date=date(2027, 12, 23), kind=Exam.Kind.MIDTERM, start_time=time(9)),
            Exam(date=date(2027, 12, 23), kind=Exam.Kind.MIDTERM, start_time=time(10)),
            Exam(date=date(2027, 12, 28), kind=Exam.Kind.MIDTERM),
        ]
        items = exam_badges(exams, today)
        self.assertEqual(
            [item["badge_text"] for item in items],
            ["In 12 days", "1 day after the previous exam", "Same day as the previous exam", "5 days after the previous exam"],
        )
        self.assertEqual([item["badge_kind"] for item in items], ["countdown", "gap", "gap", "gap"])

        for exam_date, expected in (
            (date(2027, 12, 11), "Tomorrow"),
            (date(2027, 12, 10), "Today"),
            (date(2027, 12, 9), "Done"),
        ):
            with self.subTest(expected=expected):
                self.assertEqual(exam_badges([Exam(date=exam_date)], today)[0]["badge_text"], expected)

        self.assertEqual(exam_badges([], today), [])

        early = self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 14), time(10), time(11))
        late = self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 14), time(9), time(10))
        self.assertEqual(list(exams_for_term(self.user, kind=Exam.Kind.MIDTERM)), [late, early])

    @patch("planner.views.timezone.localdate", return_value=date(2027, 12, 10))
    def test_cards_show_subject_badge_dates_and_empty_states(self, _localdate):
        self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 22), time(9), time(10), "Room 5")
        self.make_exam(self.legacy, Exam.Kind.MIDTERM, date(2027, 12, 23), time(11), time(12))

        response = self.client.get(reverse("schedule_midterms"))
        self.assertContains(response, "EXAM Alpha")
        self.assertContains(response, 'class="lecture-kind-badge exam-kind-badge kind-midterm">Midterm')
        self.assertContains(response, "Wed 22")
        self.assertContains(response, "Thursday 23 December")
        self.assertContains(response, "19 – 23 Dec 2027")
        self.assertContains(response, "09:00 - 10:00")
        self.assertContains(response, "Room 5")
        self.assertContains(response, "In 12 days")
        self.assertContains(response, "1 day after the previous exam")
        self.assertNotContains(response, "Same day as the previous exam")

        self.assertContains(
            self.client.get(reverse("schedule_finals")),
            "No finals in the current semester yet",
        )
        self.assertContains(
            self.client.get(reverse("schedule_midterms") + "?term=Spring%202027"),
            "In 12 days",
        )

    def test_empty_midterm_state_and_preselected_type(self):
        empty = self.client.get(reverse("schedule_midterms"))
        self.assertContains(empty, "No midterms in the current semester yet")
        self.assertNotContains(empty, "No midterm exams in the current semester yet")
        self.assertContains(empty, "Add exam")

        add = self.client.get(reverse("exam_add") + "?kind=final")
        self.assertEqual(add.context["form"].initial["kind"], Exam.Kind.FINAL)
        self.assertContains(add, 'value="final" selected')

        ajax = self.client.get(reverse("exam_add") + "?kind=midterm", HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertContains(ajax, "data-ajax-exam-form")
        invalid = self.client.post(
            reverse("exam_add"), self.exam_payload(end_time="08:00"),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertContains(invalid, "End time must be after the start time", status_code=422)

    def test_dashboard_shows_upcoming_midterm_and_final_separately(self):
        self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 22), time(9), time(10))
        self.make_exam(self.legacy, Exam.Kind.FINAL, date(2027, 12, 25), time(11), time(12))
        self.make_exam(self.old, Exam.Kind.MIDTERM, date(2027, 12, 1), time(9), time(10))
        fixed = timezone.make_aware(datetime(2027, 12, 10, 8, 0))
        with patch("planner.dashboard_utils.timezone.now", return_value=fixed):
            self.client.force_login(self.user)
            response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "Upcoming exams")
        self.assertContains(response, "EXAM Alpha")
        self.assertContains(response, "Midterm")
        self.assertContains(response, "EXAM Legacy")
        self.assertContains(response, "Final")

    def test_exam_calendar_helper_groups_weeks_and_weekend_extras(self):
        today = date(2026, 11, 20)
        exams = [
            Exam(date=date(2026, 11, 22), kind=Exam.Kind.MIDTERM, start_time=time(9), end_time=time(10)),  # Sun
            Exam(date=date(2026, 11, 26), kind=Exam.Kind.MIDTERM, start_time=time(11), end_time=time(12)), # Thu
            Exam(date=date(2026, 11, 27), kind=Exam.Kind.MIDTERM, start_time=time(8), end_time=time(9)),   # Fri weekend extra
            Exam(date=date(2026, 12, 7), kind=Exam.Kind.MIDTERM, start_time=time(9), end_time=time(10)),   # Mon (skips empty week)
            Exam(date=date(2026, 12, 7), kind=Exam.Kind.MIDTERM, start_time=time(13), end_time=time(14)),  # same day later
        ]
        from .exams import exam_calendar
        weeks = exam_calendar(exams, today)

        self.assertEqual(len(weeks), 3)
        self.assertEqual([w["heading"] for w in weeks], ["22 – 26 Nov 2026", "29 Nov – 3 Dec 2026", "6 – 10 Dec 2026"])
        self.assertEqual([d["key"] for d in weeks[0]["days"]], ["sun", "mon", "tue", "wed", "thu"])
        self.assertEqual([d["name"] for d in weeks[0]["days"]], ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"])
        self.assertEqual([d["day_number"] for d in weeks[0]["days"]], ["22", "23", "24", "25", "26"])
        self.assertEqual([d["header_label"] for d in weeks[0]["days"]], ["Sun 22", "Mon 23", "Tue 24", "Wed 25", "Thu 26"])
        self.assertEqual(weeks[0]["days"][0]["items"][0]["badge_text"], "In 2 days")
        self.assertEqual(weeks[0]["days"][4]["items"][0]["badge_text"], "4 days after the previous exam")
        self.assertEqual(len(weeks[0]["weekend_extras"]), 1)
        self.assertEqual(weeks[0]["weekend_extras"][0]["date_label"], "Fri 27 Nov")
        self.assertEqual(weeks[0]["weekend_extras"][0]["item"]["badge_text"], "1 day after the previous exam")
        self.assertFalse(weeks[1]["has_exams"])
        self.assertEqual(weeks[1]["weekend_extras"], [])
        self.assertTrue(weeks[2]["has_exams"])
        self.assertEqual([i["exam"].start_time for i in weeks[2]["days"][1]["items"]], [time(9), time(13)])
        self.assertEqual(weeks[2]["days"][1]["items"][1]["badge_text"], "Same day as the previous exam")

        single = exam_calendar([Exam(date=date(2027, 1, 3), kind=Exam.Kind.FINAL)], date(2027, 1, 1))
        self.assertEqual(len(single), 1)
        self.assertEqual(single[0]["heading"], "3 – 7 Jan 2027")
        self.assertEqual(single[0]["days"][0]["header_label"], "Sun 3")
        self.assertTrue(single[0]["days"][0]["is_today"] is False)

        self.assertEqual(exam_calendar([], today), [])

        boundary = exam_calendar([
            Exam(date=date(2026, 12, 31), kind=Exam.Kind.FINAL, start_time=time(9)),
            Exam(date=date(2027, 1, 2), kind=Exam.Kind.FINAL, start_time=time(9)),
        ], date(2026, 12, 30))
        # Sat Jan 2 belongs to the Sunday-start week that begins Dec 27, so it
        # appears as a weekend extra in that same week (not a hidden/second week).
        self.assertEqual([w["heading"] for w in boundary], ["27 – 31 Dec 2026"])
        self.assertEqual(boundary[0]["days"][4]["items"][0]["badge_text"], "Tomorrow")
        self.assertEqual(boundary[0]["weekend_extras"][0]["date_label"], "Sat 2 Jan")
        self.assertEqual(boundary[0]["weekend_extras"][0]["item"]["badge_text"], "2 days after the previous exam")

    @patch("planner.views.timezone.localdate", return_value=date(2027, 12, 22))
    def test_exam_calendar_highlights_today_and_places_exams_in_columns(self, _localdate):
        self.make_exam(self.subject, Exam.Kind.MIDTERM, date(2027, 12, 22), time(9), time(10), "Hall 1")
        self.make_exam(self.legacy, Exam.Kind.MIDTERM, date(2027, 12, 23), time(11), time(12))
        self.make_exam(self.old, Exam.Kind.MIDTERM, date(2027, 12, 1))  # other term hidden
        other = self.make_exam(self.foreign, Exam.Kind.MIDTERM, date(2027, 12, 22))

        response = self.client.get(reverse("schedule_midterms"))
        self.assertContains(response, "exam-week-block")
        self.assertContains(response, "19 – 23 Dec 2027")
        self.assertContains(response, 'aria-label="Wednesday 22 December"')
        self.assertContains(response, "today-day")
        self.assertContains(response, "Today")
        self.assertContains(response, "Sun 19")
        self.assertContains(response, "Thu 23")
        # exam in correct column (Wed) and not foreign/other term
        self.assertContains(response, "EXAM Alpha")
        self.assertContains(response, "EXAM Legacy")
        self.assertNotContains(response, "EXAM Old")
        self.assertNotContains(response, "EXAM Foreign")
        # action icons beside card text (same structure class)
        self.assertContains(response, "lecture-card-actions exam-card-actions")
        self.assertNotContains(response, "exam-card-side")

        # today highlight only when today in visible week
        with patch("planner.views.timezone.localdate", return_value=date(2027, 11, 1)):
            no_today = self.client.get(reverse("schedule_midterms"))
        self.assertNotContains(no_today, "today-day")

    @patch("planner.views.timezone.localdate", return_value=date(2027, 12, 10))
    def test_weekend_exam_is_shown_as_extra_not_hidden(self, _localdate):
        self.make_exam(self.subject, Exam.Kind.FINAL, date(2027, 12, 25), time(9), time(10), "Lab 2")  # Sat
        response = self.client.get(reverse("schedule_finals"))
        self.assertContains(response, "EXAM Alpha")
        self.assertContains(response, "Sat 25 Dec")
        self.assertContains(response, "exam-weekend-row")
        self.assertContains(response, "In 15 days")
        self.assertNotContains(response, "EXAM Old")
        self.assertContains(response, reverse("schedule_midterms"))
        self.assertContains(response, reverse("schedule_finals"))

    def test_dashboard_hides_weekend_lectures_but_keeps_rows(self):
        Lecture.objects.create(subject=self.subject, day_of_week="fri", start_time=time(9), end_time=time(10), room="F")
        fixed = timezone.make_aware(datetime(2027, 12, 17, 8, 0))  # Friday
        with patch("planner.dashboard_utils.timezone.now", return_value=fixed):
            self.client.force_login(self.user)
            response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "No classes today.")
        self.assertNotContains(response, ">F<")
        self.assertTrue(Lecture.objects.filter(subject=self.subject, day_of_week="fri").exists())

    def test_weekend_lecture_reminder_is_not_due(self):
        now = timezone.make_aware(datetime(2027, 12, 17, 8, 50))  # Friday
        Lecture.objects.create(subject=self.subject, day_of_week="fri", start_time=time(9, 0), end_time=time(10, 0), remind_before_minutes=10)
        self.assertEqual(due_reminders(self.user, now=now), [])

    def test_exam_reminders_are_due_and_user_scoped(self):
        now = timezone.make_aware(datetime(2027, 12, 20, 8, 50))
        exam = Exam.objects.create(
            subject=self.subject, kind=Exam.Kind.MIDTERM, date=date(2027, 12, 20),
            start_time=time(9, 0), remind_before_minutes=10,
        )
        Exam.objects.create(
            subject=self.foreign, kind=Exam.Kind.MIDTERM, date=date(2027, 12, 20),
            start_time=time(9, 0), remind_before_minutes=10,
        )
        reminders = due_reminders(self.user, now=now)
        self.assertEqual(len(reminders), 1)
        self.assertIn("exam-", reminders[0]["key"])
        self.assertIn("EXAM Alpha", reminders[0]["title"])
        self.assertIn(reverse("schedule_midterms"), reminders[0]["url"])

    def test_exam_reminder_requires_start_time(self):
        now = timezone.make_aware(datetime(2027, 12, 20, 8, 50))
        Exam.objects.create(
            subject=self.subject, kind=Exam.Kind.FINAL, date=date(2027, 12, 20),
            start_time=None, remind_before_minutes=10,
        )
        self.assertEqual(due_reminders(self.user, now=now), [])

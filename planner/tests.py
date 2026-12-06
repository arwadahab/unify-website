import csv
import json
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from .forms import SubjectForm
from .catalog import build_catalog_payload
from .models import Course, ProgramCourse, Subject, Task
from .terms import current_term, term_choices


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
        self.assertEqual(task.due_at.strftime("%Y-%m-%d %H:%M"), "2030-01-02 03:04")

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


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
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

    def test_subject_edit_form_rejects_grade_points_above_four(self):
        form = SubjectForm(
            data={"term": "Fall 2026", "instructor": "", "letter_grade": "A", "grade_points": "4.01"},
            instance=self.subject,
            user=self.user,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("Enter a value between 0 and 4", form.errors["grade_points"])

    def test_subject_edit_form_rejects_duplicate_course_in_same_term(self):
        form = SubjectForm(
            data={"term": "Fall 2026", "instructor": "", "letter_grade": "", "grade_points": ""},
            instance=Subject(user=self.user, course=self.course),
            user=self.user,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("You already have this course in Fall 2026", form.errors["term"])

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

        invalid_response = self.client.post(url, {
            "term": "Fall 2026", "instructor": "Dr. Rivera", "letter_grade": "A-",
            "grade_points": "4.5",
        }, **headers)
        self.assertEqual(invalid_response.status_code, 422)
        self.assertContains(invalid_response, "Enter a value between 0 and 4", status_code=422)

        self.client.force_login(self.other_user)
        other_response = self.client.get(url, **headers)
        self.assertEqual(other_response.status_code, 404)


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

    def test_term_choices_and_current_term_dates(self):
        self.assertEqual(len(term_choices()), 9)
        self.assertEqual(current_term(date(2026, 1, 15)), "Fall 2025")
        self.assertEqual(current_term(date(2026, 2, 1)), "Spring 2026")
        self.assertEqual(current_term(date(2026, 6, 30)), "Spring 2026")
        self.assertEqual(current_term(date(2026, 7, 1)), "Summer 2026")
        self.assertEqual(current_term(date(2026, 8, 31)), "Summer 2026")
        self.assertEqual(current_term(date(2026, 9, 1)), "Fall 2026")

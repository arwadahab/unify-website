import csv
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from django.urls import reverse

from .forms import AssessmentForm, LectureForm, SubjectForm
from .context_processors import sidebar_term
from .grades import letter_for_percent
from .catalog import build_catalog_payload
from .models import Assessment, Course, GPAStart, GPASnapshot, Lecture, ProgramCourse, Subject, Task
from .assessment_utils import due_date_label, overdue_assessments, upcoming_assessments
from .gpa_utils import by_term_breakdown, gpa_summary, round_gpa, with_starting_point
from .schedule_utils import DAY_ORDER, find_conflicts, group_by_day, today_lectures
from .terms import current_term, term_choices, term_sort_key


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


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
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
        self.assertContains(warning_response, "This lecture overlaps with:")
        self.assertContains(warning_response, "Physics, Sunday 10:00 - 11:00")
        self.assertEqual(Lecture.objects.count(), 1)

        post_data["confirm_overlap"] = "1"
        saved_response = self.client.post(reverse("lecture_add"), post_data)

        self.assertRedirects(saved_response, f"{reverse('schedule')}?term=Fall%202026")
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
            "redirect": f"{reverse('schedule')}?term=Fall+2026",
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

        self.assertRedirects(response, f"{reverse('schedule')}?term=Fall%202026")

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
        self.assertEqual(len(term_choices()), 10)
        self.assertIn("fall 2027", term_choices())
        for configured_term in ("Fall 2025", "Spring 2026", "Summer 2026", "Fall 2026"):
            with self.subTest(configured_term=configured_term), override_settings(CURRENT_TERM=configured_term):
                self.assertEqual(current_term(), configured_term)
                self.assertIn(configured_term, term_choices())
                self.assertEqual(len(term_choices()), 9)
        with override_settings(CURRENT_TERM="Winter 2029"):
            self.assertEqual(current_term(), "Winter 2029")
            self.assertIn("Winter 2029", term_choices())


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


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"], TIME_ZONE="Africa/Cairo")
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

from datetime import timedelta
import re

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.core.validators import MaxValueValidator, MinValueValidator


class Department(models.TextChoices):
    ELCN = "ELCN", "Electronics & Communications"
    CMPN = "CMPN", "Computer"


class Task(models.Model):
    # Every task belongs to one user; deleting the user deletes their tasks
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=150)
    PRIORITY_CHOICES = [("low", "Low"), ("medium", "Medium"), ("high", "High")]
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="medium")
    due_at = models.DateTimeField(blank=True, null=True)
    is_done = models.BooleanField(default=False)

    def __str__(self):
        # How a task is displayed in the admin list
        return self.title

    @property
    def due_label(self):
        if not self.due_at:
            return ""
        due = timezone.localtime(self.due_at)
        today = timezone.localdate()
        if due.date() == today:
            return f"Today, {due.strftime('%-I:%M %p')}"
        if due.date() == today + timedelta(days=1):
            return "Tomorrow"
        return due.strftime("%b %-d")


class Course(models.Model):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=150)
    credits = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["code", "name"], name="unique_course_code_name"),
        ]
        ordering = ["name", "code"]

    def __str__(self):
        return f"{self.code} — {self.name}"


class ProgramCourse(models.Model):
    class Kind(models.TextChoices):
        REQUIRED = "required", "Required"
        ELECTIVE = "elective", "Elective"
        TRAINING = "training", "Training"

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="program_placements")
    department = models.CharField(max_length=4, choices=Department.choices)
    term_order = models.IntegerField()
    term_name = models.CharField(max_length=100)
    semester_no = models.IntegerField(null=True, blank=True)
    level = models.CharField(max_length=50)
    elective_slot = models.CharField(max_length=50, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["department", "course", "term_order", "elective_slot"],
                name="unique_program_course_placement",
            ),
        ]
        ordering = ["department", "term_order", "course__name"]

    def __str__(self):
        return f"{self.course.code} — {self.department} — {self.term_name}"


class Subject(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subjects")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="subjects")
    term = models.CharField(max_length=30)
    instructor = models.CharField(max_length=100, blank=True)
    letter_grade = models.CharField(max_length=3, blank=True)
    grade_points = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0, "Enter a value between 0 and 4"), MaxValueValidator(4, "Enter a value between 0 and 4")],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "course", "term"], name="unique_user_course_term"),
        ]
        ordering = ["term", "course__name"]

    def __str__(self):
        return f"{self.course.name} ({self.term})"

    @property
    def name(self):
        return self.course.name

    @property
    def code(self):
        return self.course.code

    @property
    def credits(self):
        return self.course.credits

    @property
    def initials(self):
        ignored_words = {"and", "of", "the", "to", "for", "in"}
        words = [word for word in re.findall(r"[A-Za-z]+", self.course.name) if word.lower() not in ignored_words]
        if not words:
            return ""
        if len(words) == 1:
            return words[0][:2].upper()
        return f"{words[0][0]}{words[1][0]}".upper()

    @property
    def accent(self):
        color_number = sum(ord(character) for character in self.course.code) % 5 + 1
        return f"accent-{color_number}"

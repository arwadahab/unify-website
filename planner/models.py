from datetime import timedelta
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.core.validators import MaxValueValidator, MinValueValidator

from .schedule_utils import DAY_ORDER


class Department(models.TextChoices):
    ELCN = "ELCN", "Electronics & Communications"
    CMPN = "CMPN", "Computer"


class Task(models.Model):
    # Every task belongs to one user; deleting the user deletes their tasks
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=150)
    PRIORITY_CHOICES = [("low", "Low"), ("medium", "Medium"), ("high", "High")]
    REMINDER_CHOICES = [
        (None, "No reminder"),
        (10, "10 minutes before"),
        (15, "15 minutes before"),
        (30, "30 minutes before"),
        (60, "1 hour before"),
        (120, "2 hours before"),
        (1440, "1 day before"),
    ]
    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default="medium")
    due_at = models.DateTimeField(blank=True, null=True)
    remind_before_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=REMINDER_CHOICES,
    )
    is_done = models.BooleanField(default=False)

    def __str__(self):
        # How a task is displayed in the admin list
        return self.title

    @property
    def due_label(self):
        if not self.due_at:
            return ""
        from .assessment_utils import due_date_label

        return due_date_label(self.due_at)


class SemesterConfig(models.Model):
    start_date = models.DateField(default=settings.SEMESTER_START, verbose_name="Semester start date")
    duration_weeks = models.PositiveSmallIntegerField(
        default=settings.SEMESTER_WEEKS,
        validators=[MinValueValidator(1), MaxValueValidator(52)],
        verbose_name="Semester length in weeks",
    )

    class Meta:
        verbose_name = "semester settings"
        verbose_name_plural = "semester settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Semester starts {self.start_date} ({self.duration_weeks} weeks)"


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


class Lecture(models.Model):
    KIND_LECTURE = "lecture"
    KIND_SECTION = "section"
    KIND_LAB = "lab"
    KIND_CHOICES = [
        (KIND_LECTURE, "Lecture"),
        (KIND_SECTION, "Section"),
        (KIND_LAB, "Lab"),
    ]
    DAY_CHOICES = [
        ("mon", "Monday"),
        ("tue", "Tuesday"),
        ("wed", "Wednesday"),
        ("thu", "Thursday"),
        ("fri", "Friday"),
        ("sat", "Saturday"),
        ("sun", "Sunday"),
    ]
    REMINDER_CHOICES = [
        (None, "No reminder"),
        (10, "10 minutes before"),
        (15, "15 minutes before"),
        (30, "30 minutes before"),
        (60, "1 hour before"),
        (120, "2 hours before"),
        (1440, "1 day before"),
    ]

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="lectures")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=KIND_LECTURE)
    day_of_week = models.CharField(max_length=3, choices=DAY_CHOICES)
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.CharField(max_length=50, blank=True)
    remind_before_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=REMINDER_CHOICES,
    )

    class Meta:
        ordering = [
            models.Case(
                *[models.When(day_of_week=day, then=index) for index, day in enumerate(DAY_ORDER)],
                output_field=models.IntegerField(),
            ),
            "start_time",
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_time__gt=models.F("start_time")),
                name="lecture_end_after_start",
            ),
        ]

    def __str__(self):
        return f"{self.subject} — {self.get_day_of_week_display()} {self.start_time:%H:%M}"


class GPAStart(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="gpa_start",
    )
    credits = models.DecimalField(
        max_digits=6,
        decimal_places=1,
        default=0,
        validators=[MinValueValidator(0)],
    )
    gpa = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(4)],
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Starting GPA for {self.user}"


class GPASnapshot(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="gpa_snapshots",
    )
    label = models.CharField(max_length=60, blank=True)
    gpa = models.DecimalField(max_digits=3, decimal_places=2)
    total_credits = models.DecimalField(max_digits=6, decimal_places=1)
    quality_points = models.DecimalField(max_digits=8, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.label or f"GPA {self.gpa}"


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="profile",
    )
    code = models.CharField(max_length=32, unique=True, null=True, blank=True)

    def __str__(self):
        return self.code or f"Profile for {self.user}"


class Assessment(models.Model):
    class Type(models.TextChoices):
        QUIZ = "quiz", "Quiz"
        ASSIGNMENT = "assignment", "Assignment"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DONE = "done", "Done"

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="assessments")
    title = models.CharField(max_length=150)
    type = models.CharField(max_length=12, choices=Type.choices)
    due_at = models.DateTimeField()
    weight = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[
            MinValueValidator(0, "Enter a value between 0 and 100"),
            MaxValueValidator(100, "Enter a value between 0 and 100"),
        ],
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    short_note = models.CharField(max_length=140, blank=True)
    remind_before_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=Lecture.REMINDER_CHOICES,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["subject", "due_at"], name="assessment_subject_due_idx")]

    def __str__(self):
        return self.title

    @property
    def is_done(self):
        return self.status == self.Status.DONE

    @property
    def is_overdue(self):
        return self.status == self.Status.PENDING and self.due_at < timezone.now()

    @property
    def due_label(self):
        from .assessment_utils import due_date_label

        return due_date_label(self.due_at, overdue=self.is_overdue)


class Exam(models.Model):
    class Kind(models.TextChoices):
        MIDTERM = "midterm", "Midterm"
        FINAL = "final", "Final"

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="exams")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    date = models.DateField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    room = models.CharField(max_length=50, blank=True)
    remind_before_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=Lecture.REMINDER_CHOICES,
    )

    class Meta:
        ordering = ["date", "start_time", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(start_time__isnull=True)
                    | models.Q(end_time__isnull=True)
                    | models.Q(end_time__gt=models.F("start_time"))
                ),
                name="exam_end_after_start_when_both_set",
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} — {self.subject} — {self.date}"


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notes")
    # A note without a subject is a general note.
    subject = models.ForeignKey(
        Subject, null=True, blank=True, on_delete=models.CASCADE, related_name="notes",
    )
    lecture = models.ForeignKey(
        Lecture, null=True, blank=True, on_delete=models.SET_NULL, related_name="notes",
    )
    title = models.CharField(max_length=150, blank=True)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]
        indexes = [models.Index(fields=["user", "subject", "updated_at"], name="note_user_subject_updated_idx")]

    def clean(self):
        super().clean()
        if not self.lecture_id:
            return
        if not self.subject_id:
            raise ValidationError({"lecture": "Choose a subject before choosing a lecture."})
        if self.lecture.subject_id != self.subject_id:
            raise ValidationError({"lecture": "Choose a lecture from the selected subject."})

    def __str__(self):
        first_line = self.body.splitlines()[0] if self.body.splitlines() else ""
        return self.title or first_line[:150]

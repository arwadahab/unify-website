import json

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import transaction

from .account_utils import get_user_code, normalize_student_code
from .models import Assessment, Exam, GPAStart, Lecture, Note, Subject, UserProfile
from .grades import GRADE_CHOICES, POINTS, points_for
from .schedule_utils import DAY_LABELS, SCHEDULE_DAYS, find_conflicts
from .terms import canonical_term, current_term, current_term_subjects, filter_term_queryset, is_current_term, same_term, term_choices, term_sort_key


class SignUpForm(UserCreationForm):
    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    code = forms.CharField(required=True, widget=forms.TextInput(attrs={"maxlength": 32}))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "last_name", "username")

    def clean_code(self):
        try:
            return normalize_student_code(self.cleaned_data["code"])
        except ValidationError as error:
            raise forms.ValidationError(error.messages) from error

    def clean_username(self):
        username = super().clean_username()
        if UserProfile.objects.filter(code__iexact=username).exists():
            raise forms.ValidationError("That username is already used as a student code.")
        return username


class ProfileForm(forms.ModelForm):
    code = forms.CharField(required=True, label="Code", widget=forms.TextInput(attrs={"maxlength": 32}))

    class Meta:
        model = User
        fields = ("first_name", "last_name")
        widgets = {
            "first_name": forms.TextInput(attrs={"dir": "auto"}),
            "last_name": forms.TextInput(attrs={"dir": "auto"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current_code = get_user_code(self.instance)
        if current_code:
            self.initial["code"] = current_code
            self.fields["code"].disabled = True
            self.fields["code"].widget.attrs["readonly"] = "readonly"
        self.order_fields(["code", "first_name", "last_name"])

    def clean_code(self):
        current_code = get_user_code(self.instance)
        if current_code:
            return current_code
        try:
            return normalize_student_code(self.cleaned_data["code"], user=self.instance)
        except ValidationError as error:
            raise forms.ValidationError(error.messages) from error

    def save(self, commit=True):
        user = super().save(commit=False)
        if not commit:
            return user
        code = self.cleaned_data["code"]
        with transaction.atomic():
            user.save()
            profile, _ = UserProfile.objects.get_or_create(user=user)
            if not profile.code:
                profile.code = code
                profile.save(update_fields=["code"])
        return user


class DeleteAccountForm(forms.Form):
    password = forms.CharField(widget=forms.PasswordInput, label="Password")
    confirm = forms.BooleanField(required=True, label="I understand this permanently deletes my account")


class SubjectForm(forms.ModelForm):
    term = forms.CharField(widget=forms.Select(choices=[(term, term) for term in term_choices()]))
    letter_grade = forms.ChoiceField(choices=GRADE_CHOICES, required=False)
    grade_points = forms.CharField(required=False, widget=forms.TextInput(attrs={"readonly": "readonly"}))

    class Meta:
        model = Subject
        fields = ("term", "instructor", "letter_grade", "grade_points")

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["term"] = canonical_term(self.instance.term)
        self.fields["instructor"].widget.attrs.update({
            "maxlength": 100,
            "placeholder": "Doctor name (optional)",
            "dir": "auto",
        })
        self.fields["letter_grade"].widget.attrs["data-grade-points"] = json.dumps(
            {letter: str(points) for letter, points in POINTS.items()}
        )

    def clean_term(self):
        term = canonical_term(self.cleaned_data["term"])
        if not any(same_term(term, choice) for choice in term_choices()):
            raise forms.ValidationError("Choose a valid term.")
        return term

    def clean(self):
        cleaned_data = super().clean()
        term = cleaned_data.get("term")
        if term and self.user:
            existing = Subject.objects.filter(user=self.user, course=self.instance.course, term__iexact=term)
            if self.instance.pk:
                existing = existing.exclude(pk=self.instance.pk)
            if existing.exists():
                self.add_error("term", f"You already have this course in {term}")
        cleaned_data["grade_points"] = points_for(cleaned_data.get("letter_grade"))
        return cleaned_data


class SubjectChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, subject):
        return f"{subject.course.code} - {subject.course.name}"


class LectureForm(forms.ModelForm):
    kind = forms.ChoiceField(
        choices=Lecture.KIND_CHOICES,
        required=False,
        widget=forms.Select(attrs={"aria-label": "Class type", "required": "required"}),
    )
    subject = SubjectChoiceField(queryset=Subject.objects.none(), error_messages={"invalid_choice": "Choose a subject from the current term."})
    # Validation keeps every stored choice so legacy Friday/Saturday rows can be
    # edited; the visible widget is restricted to the Schedule's five days below.
    day_of_week = forms.ChoiceField(
        choices=Lecture.DAY_CHOICES,
        widget=forms.Select(attrs={"aria-label": "Day"}),
    )
    term = forms.CharField(widget=forms.HiddenInput)
    remind_before_minutes = forms.TypedChoiceField(
        choices=Lecture.REMINDER_CHOICES,
        coerce=lambda value: int(value) if value else None,
        empty_value=None,
        required=False,
    )
    confirm_overlap = forms.BooleanField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Lecture
        fields = (
            "kind", "subject", "day_of_week", "start_time", "end_time", "room",
            "remind_before_minutes",
        )
        widgets = {
            "start_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "end_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "room": forms.TextInput(attrs={"dir": "auto"}),
        }

    def __init__(self, *args, user=None, term=None, locked_subject=None, **kwargs):
        self.user = user
        self.locked_subject = locked_subject
        if term is None and kwargs.get("instance") and kwargs["instance"].pk:
            term = kwargs["instance"].subject.term
        self.term = term or ""
        super().__init__(*args, **kwargs)
        subjects = current_term_subjects(user)
        if self.instance.pk and self.instance.subject_id:
            subjects = subjects | Subject.objects.filter(user=user, pk=self.instance.subject_id).select_related("course")
        if locked_subject is not None:
            subjects = subjects.filter(pk=locked_subject.pk)
            self.initial["subject"] = locked_subject
        self.fields["subject"].queryset = subjects
        self.fields["subject"].error_messages["invalid_choice"] = f"Choose a subject from the current term ({current_term()})."
        self.fields["subject"].widget.choices = [
            ("", "Choose a subject"),
            *[(subject.pk, f"{subject.course.code} - {subject.course.name}") for subject in subjects],
        ]
        self.fields["day_of_week"].widget.choices = [
            (day, DAY_LABELS[day]) for day in SCHEDULE_DAYS
        ]
        self.fields["kind"].initial = self.instance.kind or Lecture.KIND_LECTURE
        self.fields["term"].initial = self.term
        self.conflicts = []

    @property
    def day_requires_change(self):
        instance = getattr(self, "instance", None)
        return bool(instance and instance.pk and instance.day_of_week not in SCHEDULE_DAYS)

    def clean_kind(self):
        return self.cleaned_data.get("kind") or self.instance.kind or Lecture.KIND_LECTURE

    def clean_day_of_week(self):
        day = self.cleaned_data.get("day_of_week")
        if day not in SCHEDULE_DAYS:
            raise forms.ValidationError("Choose a weekday between Sunday and Thursday.")
        return day

    def clean(self):
        cleaned_data = super().clean()
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        subject = cleaned_data.get("subject")

        if start_time and end_time and end_time <= start_time:
            self.add_error("end_time", "End time must be after the start time")
        elif subject and start_time and end_time:
            self.conflicts = list(find_conflicts(
                self.user,
                subject.term,
                cleaned_data.get("day_of_week"),
                start_time,
                end_time,
                exclude_id=self.instance.pk,
            ))
        return cleaned_data


class ExamForm(forms.ModelForm):
    kind = forms.ChoiceField(
        choices=Exam.Kind.choices,
        required=True,
        widget=forms.Select(attrs={"aria-label": "Exam type", "required": "required"}),
    )
    subject = SubjectChoiceField(
        queryset=Subject.objects.none(),
        error_messages={"invalid_choice": "Choose a subject from the current term."},
    )
    remind_before_minutes = forms.TypedChoiceField(
        choices=Lecture.REMINDER_CHOICES,
        coerce=lambda value: int(value) if value else None,
        empty_value=None,
        required=False,
    )

    class Meta:
        model = Exam
        fields = ("subject", "kind", "date", "start_time", "end_time", "room", "remind_before_minutes")
        widgets = {
            "date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "start_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "end_time": forms.TimeInput(format="%H:%M", attrs={"type": "time"}),
            "room": forms.TextInput(attrs={"dir": "auto"}),
        }

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        subjects = current_term_subjects(user)
        self.fields["subject"].queryset = subjects
        self.fields["subject"].widget.choices = [
            ("", "Choose a subject"),
            *[(subject.pk, f"{subject.course.code} - {subject.course.name}") for subject in subjects],
        ]
        self.fields["subject"].error_messages["invalid_choice"] = f"Choose a subject from the current term ({current_term()})."
        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("kind", Exam.Kind.MIDTERM)

    def clean_kind(self):
        kind = self.cleaned_data.get("kind")
        if kind not in dict(Exam.Kind.choices):
            raise forms.ValidationError("Choose a valid exam type.")
        return kind

    def clean_subject(self):
        subject = self.cleaned_data.get("subject")
        if subject:
            if subject.user_id != self.user.pk:
                raise forms.ValidationError("Choose one of your subjects.")
            if not is_current_term(subject.term):
                raise forms.ValidationError(f"Choose a subject from the current term ({current_term()}).")
        return subject

    def clean(self):
        cleaned_data = super().clean()
        start_time = cleaned_data.get("start_time")
        end_time = cleaned_data.get("end_time")
        if start_time and end_time and end_time <= start_time:
            self.add_error("end_time", "End time must be after the start time")
        return cleaned_data


class GPAStartForm(forms.ModelForm):
    gpa = forms.DecimalField(
        max_digits=3,
        decimal_places=2,
        min_value=0,
        max_value=4,
        error_messages={
            "min_value": "Enter a value between 0 and 4",
            "max_value": "Enter a value between 0 and 4",
        },
    )

    class Meta:
        model = GPAStart
        fields = ("credits", "gpa")
        widgets = {
            "credits": forms.NumberInput(attrs={"step": "0.1", "min": "0"}),
            "gpa": forms.NumberInput(attrs={"step": "0.01", "min": "0", "max": "4"}),
        }


class GPASnapshotForm(forms.Form):
    label = forms.CharField(max_length=60, required=False)


class AssessmentForm(forms.ModelForm):
    type = forms.ChoiceField(
        choices=Assessment.Type.choices,
        required=True,
        initial=Assessment.Type.QUIZ,
        widget=forms.RadioSelect,
    )
    subject = SubjectChoiceField(
        queryset=Subject.objects.none(),
        error_messages={"invalid_choice": "Choose a subject from the current term."},
    )
    weight = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        required=False,
        min_value=0,
        max_value=100,
        widget=forms.NumberInput(attrs={"min": "0", "max": "100", "step": "0.01", "placeholder": "0.00"}),
        error_messages={
            "min_value": "Enter a value between 0 and 100",
            "max_value": "Enter a value between 0 and 100",
        },
    )
    short_note = forms.CharField(
        required=False,
        max_length=140,
        widget=forms.Textarea(attrs={"rows": 2, "maxlength": 140, "dir": "auto"}),
    )
    remind_before_minutes = forms.TypedChoiceField(
        choices=Lecture.REMINDER_CHOICES,
        coerce=lambda value: int(value) if value else None,
        empty_value=None,
        required=False,
    )

    class Meta:
        model = Assessment
        fields = (
            "subject", "title", "type", "due_at", "weight", "short_note",
            "remind_before_minutes",
        )
        widgets = {
            "title": forms.TextInput(attrs={"dir": "auto"}),
            "due_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local", "step": "60"},
            ),
        }

    def __init__(self, *args, user=None, locked_subject=None, **kwargs):
        self.user = user
        self.locked_subject = locked_subject
        super().__init__(*args, **kwargs)
        subjects = current_term_subjects(user)
        if self.instance.pk and self.instance.subject_id:
            subjects = subjects | Subject.objects.filter(user=user, pk=self.instance.subject_id).select_related("course")
        if locked_subject is not None:
            subjects = subjects.filter(pk=locked_subject.pk)
            self.initial["subject"] = locked_subject
            self.fields["subject"].widget = forms.HiddenInput()
        self.fields["subject"].queryset = subjects

        self.fields["subject"].error_messages["invalid_choice"] = f"Choose a subject from the current term ({current_term()})."
        self.fields["subject"].choices = [("", "Choose a subject")] + [
            (subject.pk, f"{subject.course.code} - {subject.course.name}") for subject in subjects
        ]
        if not self.is_bound and not self.instance.pk:
            self.initial.setdefault("type", Assessment.Type.QUIZ)
        self.fields["due_at"].label = "Due date and time"
        self.fields["weight"].label = "Weight (%)"
        self.fields["short_note"].label = "Short note"
        self.fields["remind_before_minutes"].label = "Reminder"


class NoteForm(forms.ModelForm):
    subject = SubjectChoiceField(queryset=Subject.objects.none(), required=False, error_messages={"invalid_choice": "Choose a subject from the current term."})
    lecture = forms.ModelChoiceField(queryset=Lecture.objects.none(), required=False)

    class Meta:
        model = Note
        fields = ("subject", "lecture", "title", "body")
        widgets = {
            "title": forms.TextInput(attrs={"maxlength": 150, "placeholder": "Optional title", "dir": "auto"}),
            "body": forms.Textarea(attrs={"rows": 8, "placeholder": "Write your note...", "dir": "auto"}),
        }

    def __init__(self, *args, user=None, locked_subject=None, locked_lecture=None, **kwargs):
        self.user = user
        self.locked_subject = locked_subject
        self.locked_lecture = locked_lecture
        super().__init__(*args, **kwargs)
        subjects = current_term_subjects(user)
        if self.instance.pk and self.instance.subject_id:
            subjects = subjects | Subject.objects.filter(user=user, pk=self.instance.subject_id).select_related("course")
        if locked_subject is not None:
            subjects = subjects.filter(pk=locked_subject.pk)
            self.initial["subject"] = locked_subject
            self.fields["subject"].widget = forms.HiddenInput()
            # Opened from a subject or lecture: never save it as a general note.
            self.fields["subject"].required = True
        self.fields["subject"].queryset = subjects
        self.fields["subject"].error_messages["invalid_choice"] = f"Choose a subject from the current term ({current_term()})."

        self.fields["subject"].choices = [("", "General note (no subject)")] + [
            (subject.pk, f"{subject.course.code} - {subject.course.name}") for subject in subjects
        ]

        lectures = Lecture.objects.filter(subject__in=subjects).select_related("subject", "subject__course")
        if self.instance.pk and self.instance.lecture_id:
            lectures = lectures | Lecture.objects.filter(pk=self.instance.lecture_id, subject__user=user).select_related("subject", "subject__course")
        if locked_subject is not None:
            lectures = lectures.filter(subject=locked_subject)
        if locked_lecture is not None:
            lectures = lectures.filter(pk=locked_lecture.pk)
            self.initial["lecture"] = locked_lecture
            self.fields["lecture"].widget = forms.HiddenInput()
        elif self.instance.pk and self.instance.lecture_id:
            self.initial["lecture"] = self.instance.lecture_id
        self.fields["lecture"].queryset = lectures
        self.fields["lecture"].choices = [
            ("", "No specific lecture"),
            *[(lecture.pk, f"{lecture.get_day_of_week_display()} {lecture.start_time:%H:%M} · {lecture.get_kind_display()} · {lecture.subject.course.code}")
              for lecture in lectures.order_by("subject__term", "subject__course__name", "day_of_week", "start_time")],
        ]
        self.lecture_subject_map = {
            str(lecture.pk): lecture.subject_id for lecture in lectures
        }
        self.fields["lecture"].widget.attrs["data-lecture-subject-map"] = json.dumps(self.lecture_subject_map)

    def clean(self):
        cleaned_data = super().clean()
        # Note.clean() checks that the lecture matches the chosen subject.
        lecture = cleaned_data.get("lecture")
        if lecture and lecture.subject.user_id != self.user.pk:
            self.add_error("lecture", "Choose one of your lectures.")
        return cleaned_data

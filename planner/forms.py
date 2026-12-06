from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django import forms

from .models import Subject
from .grades import LETTER_GRADE_CHOICES
from .terms import term_choices


class SignUpForm(UserCreationForm):
    email = forms.EmailField(required=True)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
        return user


class SubjectForm(forms.ModelForm):
    term = forms.ChoiceField(choices=[(term, term) for term in term_choices()])
    letter_grade = forms.ChoiceField(choices=LETTER_GRADE_CHOICES, required=False)

    class Meta:
        model = Subject
        fields = ("term", "instructor", "letter_grade", "grade_points")
        error_messages = {
            "grade_points": {
                "min_value": "Enter a value between 0 and 4",
                "max_value": "Enter a value between 0 and 4",
            },
        }

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields["instructor"].widget.attrs.update({
            "maxlength": 100,
            "placeholder": "Doctor name (optional)",
        })
        self.fields["grade_points"].widget.attrs.update({
            "placeholder": "e.g. 3.7",
            "inputmode": "decimal",
        })

    def clean(self):
        cleaned_data = super().clean()
        term = cleaned_data.get("term")
        if term and self.user:
            existing = Subject.objects.filter(user=self.user, course=self.instance.course, term=term)
            if self.instance.pk:
                existing = existing.exclude(pk=self.instance.pk)
            if existing.exists():
                self.add_error("term", f"You already have this course in {term}")
        return cleaned_data

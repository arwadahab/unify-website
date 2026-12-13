import re

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from .models import UserProfile


_STUDENT_CODE = re.compile(r"[A-Za-z0-9_-]{3,32}")


def normalize_student_code(value, *, user=None):
    code = str(value or "").strip()
    if not 3 <= len(code) <= 32:
        raise ValidationError("Code must be between 3 and 32 characters.")
    if not _STUDENT_CODE.fullmatch(code):
        raise ValidationError("Use only letters, digits, hyphens, and underscores in the code.")

    code = code.upper()
    existing_codes = UserProfile.objects.filter(code__iexact=code)
    existing_usernames = get_user_model()._default_manager.filter(username__iexact=code)
    if user is not None and user.pk:
        existing_codes = existing_codes.exclude(user_id=user.pk)
        existing_usernames = existing_usernames.exclude(pk=user.pk)
    if existing_codes.exists():
        raise ValidationError("That code is already in use.")
    if existing_usernames.exists():
        raise ValidationError("That code is already used as another user's username.")
    return code


def get_user_code(user):
    if not getattr(user, "is_authenticated", False):
        return ""
    return UserProfile.objects.filter(user_id=user.pk).values_list("code", flat=True).first() or ""

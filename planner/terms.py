import re

from django.conf import settings
from django.db.models import Q, Sum, Value
from django.db.models.functions import Coalesce


SEASON_ORDER = {"Spring": 0, "Summer": 1, "Fall": 2}
_KNOWN_TERM = re.compile(r"^(spring|summer|fall)\s+(\d{4})$", re.IGNORECASE)


def canonical_term(value):
    value = " ".join(str(value or "").split())
    match = _KNOWN_TERM.fullmatch(value)
    if match:
        return f"{match.group(1).title()} {match.group(2)}"
    return value


def same_term(first, second):
    return canonical_term(first).casefold() == canonical_term(second).casefold()


def current_term():
    return canonical_term(settings.CURRENT_TERM)


def is_current_term(value):
    return same_term(value, current_term())


def current_term_subjects(user):
    from .models import Subject

    return filter_term_queryset(
        Subject.objects.filter(user=user).select_related("course"), current_term(),
    )


def current_term_notes(user):
    """Return the user's general notes plus notes for current-term subjects."""
    from .models import Note

    return Note.objects.filter(user=user).filter(
        Q(subject__isnull=True) | Q(subject__in=current_term_subjects(user)),
    )


def unique_terms(values):
    terms = []
    for value in values:
        term = canonical_term(value)
        if term and not any(same_term(term, existing) for existing in terms):
            terms.append(term)
    return terms


def filter_term_queryset(queryset, term, field="term"):
    if not term or str(term).casefold() == "all":
        return queryset
    target_term = current_term() if str(term).casefold() == "current" else canonical_term(term)
    return queryset.filter(**{f"{field}__iexact": target_term})


def total_subject_credit_hours(user):
    """Credit hours of the user's courses; a repeated course counts once."""
    from .models import Course, Subject

    return Course.objects.filter(pk__in=Subject.objects.filter(user=user).values("course")).aggregate(
        total=Coalesce(Sum("credits"), Value(0)),
    )["total"]


def term_choices():
    choices = [f"{season} {year}" for year in range(2025, 2028) for season in ("Fall", "Spring", "Summer")]
    return unique_terms([*choices, current_term()])


def term_sort_key(term):
    term = canonical_term(term)
    try:
        season, year = term.rsplit(" ", 1)
        return int(year), SEASON_ORDER.get(season.title(), len(SEASON_ORDER)), season.casefold(), term.casefold()
    except (AttributeError, ValueError):
        return 0, len(SEASON_ORDER) + 1, "", str(term).casefold()

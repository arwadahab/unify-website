"""Grading scale of the university (from the student handbook, page 4).

This file is the single source of truth: the subject form, the GPA page and the
tests should all import from here instead of repeating the numbers.
"""
from decimal import Decimal

# (letter, grade points, minimum percentage).
# A percentage gets the first row whose minimum it reaches, so 97 and above is A+,
# 93 up to (not including) 97 is A, and so on. F is everything below 60.
GRADE_SCALE = [
    ("A+", Decimal("4.0"), 97),
    ("A", Decimal("4.0"), 93),
    ("A-", Decimal("3.7"), 89),
    ("B+", Decimal("3.3"), 84),
    ("B", Decimal("3.0"), 80),
    ("B-", Decimal("2.7"), 76),
    ("C+", Decimal("2.3"), 73),
    ("C", Decimal("2.0"), 70),
    ("C-", Decimal("1.7"), 67),
    ("D+", Decimal("1.3"), 64),
    ("D", Decimal("1.0"), 60),
    ("F", Decimal("0.0"), 0),
]

POINTS = {letter: points for letter, points, _ in GRADE_SCALE}

# Marks that are recorded but never counted in the GPA
# (pass-only courses, or courses the student withdrew from).
NON_GPA_MARKS = [("P", "Pass"), ("W", "Withdrawn")]

# Choices for a form field. The empty value means "no grade yet".
GRADE_CHOICES = (
    [("", "No grade yet")]
    + [(letter, letter) for letter, _, _ in GRADE_SCALE]
    + [(mark, f"{mark} ({label})") for mark, label in NON_GPA_MARKS]
)


def points_for(letter):
    """Grade points for a letter, or None for P, W and an empty grade."""
    return POINTS.get(letter)


def counts_in_gpa(letter):
    """True only for the graded letters A+ to F."""
    return letter in POINTS


def letter_for_percent(percent):
    """Letter for a percentage between 0 and 100."""
    value = Decimal(str(percent))
    if value < 0 or value > 100:
        raise ValueError("percentage must be between 0 and 100")
    for letter, _, minimum in GRADE_SCALE:
        if value >= minimum:
            return letter


def gpa(entries):
    """GPA from (letter, credit_hours) pairs.

    Subjects without a counted grade (empty, P, W) and subjects with 0 credit
    hours are skipped. Returns None when nothing counts. The caller rounds the
    result, because the university's rounding rule is not known yet.
    """
    total_points = Decimal("0")
    total_credits = Decimal("0")
    for letter, credits in entries:
        points = points_for(letter)
        credits = Decimal(str(credits or 0))
        if points is None or credits == 0:
            continue
        total_points += points * credits
        total_credits += credits
    if total_credits == 0:
        return None
    return total_points / total_credits

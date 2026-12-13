from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from .grades import counts_in_gpa, points_for
from .models import GPAStart, Subject
from .terms import canonical_term, term_sort_key


def gpa_summary(entries):
    quality_points = Decimal("0")
    credits = Decimal("0")
    subject_count = 0

    for letter, subject_credits in entries:
        subject_credits = Decimal(str(subject_credits or 0))
        if not counts_in_gpa(letter) or subject_credits <= 0:
            continue
        points = points_for(letter)
        quality_points += points * subject_credits
        credits += subject_credits
        subject_count += 1

    gpa = quality_points / credits if credits else None
    return {
        "quality_points": quality_points,
        "credits": credits,
        "gpa": gpa,
        "subject_count": subject_count,
    }


def round_gpa(value):
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def with_starting_point(summary, previous_credits=0, previous_gpa=0):
    previous_credits = Decimal(str(previous_credits or 0))
    previous_gpa = Decimal(str(previous_gpa or 0))
    quality_points = summary["quality_points"] + previous_credits * previous_gpa
    credits = summary["credits"] + previous_credits
    return {
        **summary,
        "quality_points": quality_points,
        "credits": credits,
        "gpa": quality_points / credits if credits else None,
    }


def by_term_breakdown(user):
    subjects = Subject.objects.filter(user=user).select_related("course").order_by()
    grouped = defaultdict(list)
    for subject in subjects:
        if counts_in_gpa(subject.letter_grade) and subject.course.credits > 0:
            grouped[canonical_term(subject.term)].append(subject)

    starting_point = GPAStart.objects.filter(user=user).first()
    running_quality_points = Decimal("0")
    running_credits = Decimal("0")
    if starting_point and starting_point.credits > 0:
        running_quality_points = starting_point.credits * starting_point.gpa
        running_credits = starting_point.credits

    breakdown = []
    for term in sorted(grouped, key=term_sort_key):
        term_summary = gpa_summary(
            (subject.letter_grade, subject.course.credits)
            for subject in grouped[term]
        )
        running_quality_points += term_summary["quality_points"]
        running_credits += term_summary["credits"]
        breakdown.append({
            "term": term,
            "credits": term_summary["credits"],
            "quality_points": term_summary["quality_points"],
            "term_gpa": term_summary["gpa"],
            "running_gpa": (
                running_quality_points / running_credits if running_credits else None
            ),
            "subject_count": term_summary["subject_count"],
        })
    return breakdown

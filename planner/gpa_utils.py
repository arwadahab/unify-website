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


def attempt_key(subject):
    """Sort attempts from oldest to newest by term, never by created_at."""
    return term_sort_key(subject.term), subject.pk


def retaken_ids(subjects):
    """Ids of attempts replaced by a newer graded attempt at the same course.

    This is the only place that holds the repeated-course rule; gpa.js mirrors
    it for the live preview. The rule looks only at the subjects it is given, so
    passing one term keeps that term's own GPA. An attempt without a counted
    grade (empty, P, W) never replaces another one.
    """
    newest = {}
    replaced = set()
    for subject in sorted(subjects, key=attempt_key):
        if not counts_in_gpa(subject.letter_grade):
            continue
        course = (subject.user_id, subject.course_id)
        if course in newest:
            replaced.add(newest[course])
        newest[course] = subject.pk
    return replaced


def subjects_summary(subjects):
    """GPA summary of these subjects, counting each repeated course once."""
    subjects = list(subjects)
    replaced = retaken_ids(subjects)
    return gpa_summary(
        (subject.letter_grade, subject.course.credits)
        for subject in subjects if subject.pk not in replaced
    )


def cumulative_summary(user):
    """Cumulative GPA summary of a user, including the saved starting point."""
    summary = subjects_summary(Subject.objects.filter(user=user).select_related("course"))
    starting_point = GPAStart.objects.filter(user=user).first()
    if starting_point:
        summary = with_starting_point(summary, starting_point.credits, starting_point.gpa)
    return summary


def by_term_breakdown(user):
    """Each term's own GPA, and the cumulative GPA as it stood after that term.

    A retake replaces the older attempt in the running GPA only from the term of
    the retake onwards, so earlier terms keep the numbers they had.
    """
    subjects = Subject.objects.filter(user=user).select_related("course").order_by()
    grouped = defaultdict(list)
    for subject in subjects:
        if counts_in_gpa(subject.letter_grade) and subject.course.credits > 0:
            grouped[canonical_term(subject.term)].append(subject)

    starting_point = GPAStart.objects.filter(user=user).first()
    start = (starting_point.credits, starting_point.gpa) if starting_point else (0, 0)

    breakdown = []
    subjects_so_far = []
    for term in sorted(grouped, key=term_sort_key):
        subjects_so_far += grouped[term]
        term_summary = subjects_summary(grouped[term])
        breakdown.append({
            "term": term,
            "credits": term_summary["credits"],
            "quality_points": term_summary["quality_points"],
            "term_gpa": term_summary["gpa"],
            "running_gpa": with_starting_point(subjects_summary(subjects_so_far), *start)["gpa"],
            "subject_count": term_summary["subject_count"],
        })
    return breakdown

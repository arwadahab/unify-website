"""The greeting at the top of the dashboard.

To change the greetings, edit the lists below: one line of text per entry.
{name} becomes the student's first name (or the username if it is empty).
Do not use the characters { and } for anything else.
"""
import random

from django.utils import timezone
from django.utils.html import format_html

from .assessment_utils import upcoming_assessments
from .schedule_utils import today_lectures, visible_lectures_for_term
from .terms import current_term, filter_term_queryset


EARLY_MORNING = [
    "إيه الصحيان البدري ده يا {name}؟",
    "البومة صحيت قبل المنبه 🦉",
    "Up before the sun, {name}?",
    "Early start. Coffee first ☕",
    "Early birds get the grades!",
    "Someone's taking productivity seriously.",
    "Coffee hasn't kicked in yet ☕",
    "The world is still sleeping.",
]
MORNING = [
    "صباح الفل يا {name}",
    "القهوة الأول، وبعدين المحاضرات ☕",
    "Good morning, {name}",
    "New day, clean list. Where do we start?",
    "Let's get things done.",
    "Another day, another deadline.",
    "Your to-do list is waiting.",
]
AFTERNOON = [
    "نص اليوم عدّى، لسه فيه وقت",
    "Good afternoon, {name}",
    "Halfway through the day. Keep going",
    "Afternoon check-in!",
    "Still have time to make today count!",
    "Don't let the afternoon slow you down.",
    "One task at a time.",
]
EVENING = [
    "مساء الفل يا {name}",
    "كوباية شاي ونخلّص اللي ورانا 🍵",
    "مساء الإنجاز",
    "اليوم بيخلص والـ deadlines لأ",
    "Good evening, {name}",
    "What's left for today?",
    "Evening mode activated!",
    "Time to wrap things up.",
    "A little progress goes a long way.",
    "What's the plan tonight?",
]
NIGHT = [
    "نبص على بكرة قبل النوم؟",
    "لسه فيه طاقة؟",
    "One small task, then rest",
    "Quiet night, good time to study",
    "Night owl mode activated 🦉",
    "Just one more task?",
    "Tomorrow's problems can wait.",
]
LATE_NIGHT = [
    "البومة لسه صاحية؟ 🦉",
    "إنت لسه هنا يا {name}؟",
    "نام يا هندسة، الـ deadline مستنيك بكرة",
    "Still awake, {name}?",
    "Your bed misses you 😴",
    "Sleep is also productive.",
    "One last check, then goodnight?",
]

# The hour each slot starts at, in order. Each slot lasts until the next one;
# the last one also covers the hour after midnight (00:00-00:59).
TIME_SLOTS = [
    (1, LATE_NIGHT),
    (5, EARLY_MORNING),
    (8, MORNING),
    (12, AFTERNOON),
    (17, EVENING),
    (21, NIGHT),
]

# Mixed in with the lines of the current time slot.
ANY_TIME = [
    "Error 404: Free time not found.",
    "Your GPA called. It wants attention.",
]
# Only between 05:00 and 16:59.
ANY_TIME_DAYTIME = ["Hopefully, no surprise quizzes today."]
# Only when a pending assessment is due within 3 days.
ANY_TIME_DEADLINE_SOON = ["الـ deadline بيقرّب، خد بالك!"]

# Shown instead of everything above, in this order of importance.
DUE_TODAY = [
    "فيه تسليم النهارده، نبدأ بيه؟",
    "Something is due today. Start there?",
]
DUE_TOMORROW = [
    "فيه حاجة معادها بكرة، نبص عليها؟",
    "Due tomorrow. Take a quick look?",
]
# Only between 08:00 and 16:59, for students who have lectures on other days.
NO_LECTURES_TODAY = [
    "مفيش محاضرات النهارده، يوم روقان",
    "No lectures today. Enjoy it",
]

SESSION_KEY = "last_greeting"


def time_slot_lines(hour):
    lines = TIME_SLOTS[-1][1]
    for start_hour, slot_lines in TIME_SLOTS:
        if hour >= start_hour:
            lines = slot_lines
    return lines


def greeting_lines(user, now):
    """Every line that fits this user at this local time."""
    next_assessment = filter_term_queryset(
        upcoming_assessments(user, now=now, days=3), current_term(), field="subject__term",
    ).first()
    if next_assessment:
        days_left = (timezone.localtime(next_assessment.due_at).date() - now.date()).days
        if days_left == 0:
            return DUE_TODAY
        if days_left == 1:
            return DUE_TOMORROW

    if (
        8 <= now.hour < 17
        and not today_lectures(user, date=now.date()).exists()
        and visible_lectures_for_term(user, current_term()).exists()
    ):
        return NO_LECTURES_TODAY

    lines = time_slot_lines(now.hour) + ANY_TIME
    if 5 <= now.hour < 17:
        lines = lines + ANY_TIME_DAYTIME
    if next_assessment:
        lines = lines + ANY_TIME_DEADLINE_SOON
    return lines


def pick_greeting(user, session):
    """Pick a random greeting, never the one shown on the previous visit."""
    lines = greeting_lines(user, timezone.localtime())
    line = random.choice([item for item in lines if item != session.get(SESSION_KEY)] or lines)
    session[SESSION_KEY] = line
    name = user.first_name.strip() or user.username
    return format_html(line, name=format_html("<bdi>{}</bdi>", name))

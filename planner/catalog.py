from django.db.models import Prefetch

from .models import Course, Department, ProgramCourse, Subject
from .terms import canonical_term, current_term, term_choices


def build_catalog_payload(user):
    placement_query = ProgramCourse.objects.order_by("term_order", "kind", "course__code")
    courses = Course.objects.prefetch_related(
        Prefetch("program_placements", queryset=placement_query)
    ).order_by("code", "name")

    course_data = []
    for course in courses:
        course_data.append({
            "id": course.id,
            "code": course.code,
            "name": course.name,
            "credits": course.credits,
            "placements": [
                {
                    "department": placement.department,
                    "term_order": placement.term_order,
                    "term_name": placement.term_name,
                    "semester_no": placement.semester_no,
                    "level": placement.level,
                    "elective_slot": placement.elective_slot,
                    "kind": placement.kind,
                }
                for placement in course.program_placements.all()
            ],
        })

    enrolled_by_term = {}
    enrollments = Subject.objects.filter(user=user).values_list("term", "course_id")
    for term, course_id in enrollments:
        enrolled_by_term.setdefault(canonical_term(term), []).append(course_id)

    semester_options = [{"value": "all", "label": "All semesters"}]
    semester_options.extend(
        {"value": str(number), "label": f"Semester {number}"}
        for number in range(1, 11)
    )
    semester_options.append({"value": "training", "label": "Summer / industrial training"})

    return {
        "departments": [
            {"value": value, "label": label}
            for value, label in Department.choices
        ],
        "semester_options": semester_options,
        "courses": course_data,
        "enrolled_by_term": enrolled_by_term,
        "terms": term_choices(),
        "current_term": current_term(),
    }

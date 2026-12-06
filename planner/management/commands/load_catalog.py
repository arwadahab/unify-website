import csv
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from planner.models import Course, Department, ProgramCourse


class Command(BaseCommand):
    help = "Load courses and study plan placements from the course catalog CSV."

    def add_arguments(self, parser):
        default_path = Path(__file__).resolve().parents[2] / "data" / "course_catalog.csv"
        parser.add_argument("--path", default=str(default_path))

    def handle(self, *args, **options):
        path = Path(options["path"])
        if not path.is_file():
            raise CommandError(f"Catalog file not found: {path}")

        try:
            with path.open(newline="", encoding="utf-8-sig") as catalog_file:
                reader = csv.DictReader(catalog_file)
                required_columns = {
                    "department", "term_order", "term_name", "semester_no", "level",
                    "elective_slot", "kind", "code", "name", "credits",
                }
                if not reader.fieldnames or not required_columns.issubset(reader.fieldnames):
                    raise CommandError("The catalog CSV is missing one or more required columns.")
                rows = list(reader)
        except OSError as error:
            raise CommandError(f"Could not read catalog file: {error}") from error

        credit_by_course = {}
        parsed_rows = []
        department_codes = {value for value, label in Department.choices}
        valid_kinds = {value for value, label in ProgramCourse.Kind.choices}
        for line_number, row in enumerate(rows, start=2):
            try:
                department = row["department"].strip()
                kind = row["kind"].strip().lower()
                code = row["code"].strip()
                name = row["name"].strip()
                credits = int(row["credits"])
                term_order = int(row["term_order"])
                semester_no = int(row["semester_no"]) if row["semester_no"].strip() else None
                term_name = row["term_name"].strip()
                level = row["level"].strip()
                elective_slot = row["elective_slot"].strip()
            except (AttributeError, KeyError, TypeError, ValueError) as error:
                raise CommandError(f"Invalid value on CSV line {line_number}: {error}") from error

            if department not in department_codes:
                raise CommandError(f"Unknown department '{department}' on CSV line {line_number}.")
            if kind not in valid_kinds:
                raise CommandError(f"Unknown course kind '{kind}' on CSV line {line_number}.")
            course_key = (code, name)
            previous_credits = credit_by_course.setdefault(course_key, credits)
            if previous_credits != credits:
                raise CommandError(
                    f"Course {code} — {name} has conflicting credit values "
                    f"({previous_credits} and {credits})."
                )
            parsed_rows.append({
                "department": department,
                "term_order": term_order,
                "term_name": term_name,
                "semester_no": semester_no,
                "level": level,
                "elective_slot": elective_slot,
                "kind": kind,
                "code": code,
                "name": name,
                "credits": credits,
            })

        course_counts = {"created": 0, "updated": 0, "unchanged": 0}
        program_counts = {"created": 0, "updated": 0, "unchanged": 0}
        courses = {}

        with transaction.atomic():
            for key, credits in credit_by_course.items():
                code, name = key
                course, created = Course.objects.get_or_create(
                    code=code,
                    name=name,
                    defaults={"credits": credits},
                )
                if created:
                    course_counts["created"] += 1
                elif course.credits != credits:
                    course.credits = credits
                    course.save(update_fields=["credits"])
                    course_counts["updated"] += 1
                else:
                    course_counts["unchanged"] += 1
                courses[key] = course

            for row in parsed_rows:
                course = courses[(row["code"], row["name"])]
                lookup = {
                    "department": row["department"],
                    "course": course,
                    "term_order": row["term_order"],
                    "elective_slot": row["elective_slot"],
                }
                defaults = {
                    "term_name": row["term_name"],
                    "semester_no": row["semester_no"],
                    "level": row["level"],
                    "kind": row["kind"],
                }
                existing = ProgramCourse.objects.filter(**lookup).first()
                changed = existing is not None and any(
                    getattr(existing, field) != value for field, value in defaults.items()
                )
                _, created = ProgramCourse.objects.update_or_create(**lookup, defaults=defaults)
                if created:
                    program_counts["created"] += 1
                elif changed:
                    program_counts["updated"] += 1
                else:
                    program_counts["unchanged"] += 1

        self.stdout.write(
            "Courses: " + ", ".join(f"{count} {label}" for label, count in course_counts.items())
        )
        self.stdout.write(
            "Program rows: " + ", ".join(f"{count} {label}" for label, count in program_counts.items())
        )

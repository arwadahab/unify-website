# Known issues

## KI-01 — Term labels vary in capitalization

Resolved at read time. Current-term filters treat values such as `fall 2027` and `Fall 2027` as the same term, and new subject terms are stored canonically. Existing strings are not rewritten. Rows for the same course in both variants are retained and shown together.

## KI-02 — Global semester dates do not match the current term

Open. `CURRENT_TERM` is `Fall 2027`, while `SEMESTER_START` and `SEMESTER_WEEKS` remain administrator-managed global settings and the configured start date appears inconsistent with the term. Confirm the correct start date before changing either value.

## KI-08 — Notes migration requires manual application

The Notes feature depends on additive migration `planner.0008_note`. It has not been applied to `db.sqlite3`; back up the database and run `python manage.py migrate` when ready. No migration command has been run against the project database during development. The Settings overview and export include notes when the Note model is available.

## KI-09 — Duplicate email addresses can differ by case

Resolved for the Settings profile form and account sign-up: both reject another account's email using a case-insensitive comparison while allowing the signed-in user's existing email. This validation currently applies to these two form paths.

## KI-10 — Keep metadata requires additional fields

The Notes UI supports Keep-style cards and text editing using the existing Note fields. Color, pin, archive, labels, reminders, and images are not persisted because they require new model fields and are outside the approved schema scope.

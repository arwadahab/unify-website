# Known issues

## KI-01 — Term labels vary in capitalization

Resolved at read time. Current-term filters treat values such as `fall 2027` and `Fall 2027` as the same term, and new subject terms are stored canonically. Existing strings are not rewritten. Rows for the same course in both variants are retained and shown together.

## KI-02 — Global semester dates do not match the current term

Open. `CURRENT_TERM` is `Fall 2027`, while `SEMESTER_START` and `SEMESTER_WEEKS` remain administrator-managed global settings and the configured start date appears inconsistent with the term. Confirm the correct start date before changing either value.

## KI-08 — Notes migration requires manual application

The Notes feature depends on additive migration `planner.0008_note`. It has not been applied to `db.sqlite3`; back up the database and run `python manage.py migrate` when ready. No migration command has been run against the project database during development. The Settings overview and export include notes when the Note model is available.

## KI-09 — Email uniqueness no longer applies to account forms

Sign-up and Settings no longer collect or edit email. Existing `User.email` values are retained and remain in account exports and Django admin search.

## KI-10 — Keep metadata requires additional fields

The Notes UI supports Keep-style cards and text editing using the existing Note fields. Color, pin, archive, labels, reminders, and images are not persisted because they require new model fields and are outside the approved schema scope.

## KI-11 — Cumulative subject credits count repeated courses across terms

The Subjects header sums every Subject row's related Course credits across all terms. If the same course is registered in multiple terms, each row contributes to the total. Confirm whether repeated courses represent retakes that should count each time.

## KI-12 — Notes Add dialog did not open

Resolved. The Notes JavaScript queried `[data-note-add-content]`, but the dialog container is identified by `id="note-add-content"`. The Add click handler now selects that existing ID before inserting the form and opening the dialog.

## KI-13 — Password reset depends on an email address

Open. The visible “Lost password?” link is currently a `#lost-password` placeholder. Django's password-reset route is available under `/accounts/password_reset/`, but its form requires an email and cannot identify accounts without one. The configured default mailer is the console backend, so reset emails are written to the application console rather than delivered. No reset behavior was changed as part of student-code login.

## KI-14 — Schedule class types require migration

Sections and labs use the existing Lecture table with the new `kind` field. Back up `db.sqlite3` and run `python manage.py migrate planner 0010_lecture_kind` before using class types in the project database. Existing lecture rows receive the default kind `lecture`.

## KI-15 — Friday/Saturday classes hidden from schedule-facing surfaces

The Schedule grid and class form use Sunday–Thursday only. Dashboard today’s classes, lecture reminders, conflict checks, Notes lecture selectors, subject detail class lists, Settings schedule counts, and user export now also ignore Friday/Saturday lecture rows. Existing Friday/Saturday rows remain stored/unchanged (read-only audit found 0).

## KI-16 — Exam migration requires manual application

The exam tabs and exam reminders depend on additive migration `planner.0011_exam` (Exam table including optional `remind_before_minutes`). It was regenerated during follow-up work and was not applied to `db.sqlite3`; back up the database and run `python manage.py migrate planner 0011_exam` when ready. No model field choices were changed and no existing rows were rewritten.

## KI-17 — Other-term subjects are not offered in Schedule/Exam forms

A read-only audit found 28 subjects outside `Fall 2027` (8 Fall 2025, 6 Spring 2025, 6 Fall 2026, 6 Spring 2026, 2 Summer 2026) for two users. None has a lecture or exam, so nothing currently becomes uneditable. The Subject select on the class and exam dialogs lists current-semester subjects only; the legacy class-form validation path still accepts an existing old-term subject so prior behavior and tests remain intact.

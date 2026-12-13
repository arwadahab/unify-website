# Development history

## 2026-12-13

- Connected dashboard lecture, GPA, deadline, overdue, and task cards to live user-scoped data through `planner/dashboard_utils.py` and individual template partials.
- Reused the existing lecture, GPA, and assessment helpers; added portable dashboard date and time labels.
- Added `DashboardTests` for authorization, live updates, current-term lectures, GPA starting point, deadline filters, and ownership.

## 2026-12-13 — Assessments and dashboard deadlines

- Changed assessment type selection to required Quiz/Assignment radio inputs with Quiz selected for new assessments, and added field, edit, and AJAX coverage.
- Styled the shared assessment dialog to match the lecture dialog, including a scrollable form body, visible footer, focus state, weight hint, and inline errors.
- Expanded dashboard deadline rows with subject code and name, portable due date and time, type, weight, note, urgency badge, and assignments links.
- Replaced non-portable due-label formatting and added fixed-date dashboard refresh tests for assessment edits, status changes, and deletion.
- Validation: 20 focused assessment/dashboard tests passed; full planner suite ran 81 tests with one existing `term_choices()` count failure.

## 2026-12-13 — Subject and lecture notes

- Added the Note model and additive migration `0008_note`, with user and subject ownership, optional lecture links, deletion behavior, ordering, and the requested index.
- Added validated create/edit/delete flows, grouped subject selection, lecture filtering, note list filters/search, and an Ajax note drawer.
- Connected notes to subject detail, lecture card counts and quick-add links, subject deletion confirmation counts, and the dashboard recent-notes card.
- Added `NoteTests` for privacy, validation, filters, persistence, Ajax, deletion behavior, and UI counts.
- Validation: 9 Note tests passed; migration check reports no changes; full planner suite ran 90 tests with one existing `term_choices()` count failure.

## 2026-12-13 — Settings and account management

- Added case-insensitive unique-email validation to signup and profile updates, and a user-scoped Settings profile form.
- Added Django password change pages, account overview counts, administrator-managed semester details, and a JSON export that excludes password data.
- Added password-confirmed account deletion with a data-count preview and staff/superuser protection.
- Added Settings templates, responsive styling, accessible delete confirmation, and `SettingsTests`.
- Added a Phase B design proposal for per-user semester configuration to `NEXT_STEPS.md`; no models or migrations were created.
- Validation: all 10 focused Settings tests passed. Full planner suite baseline and post-change each contain one existing `term_choices()` count failure.

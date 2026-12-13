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

## 2026-12-13 — Current semester across planner pages

- Added canonical term helpers and shared case-insensitive queryset filtering; `CURRENT_TERM` is `Fall 2027`, and semester start/duration were left unchanged.
- Changed Subjects to default to a pinned current-semester view with merged term counts, and canonicalized new subject writes while preserving existing strings.
- Changed Schedule, assessments, and Notes to default to the current term with explicit other-term and all-term navigation; status counts and dashboard deadlines/notes now follow the current term.
- Added mixed-case term regression tests and documented the current-semester rule, KI-01 resolution, and still-open KI-02.
- Validation: all 109 planner tests pass. A read-only duplicate audit found no same-course Fall 2027 capitalization pairs. No model, migration, or stored-data changes were made.

## 2026-12-13 — Keep-style Notes

- Replaced Notes list edit actions with keyboard-accessible, masonry-style cards headed by the subject name, with optional title, clamped note text, and hover/touch delete controls.
- Added a centered popup that autosaves changed title/body text through the existing edit endpoint, plus an independent Move panel that reuses the existing user-scoped form validation for subject and lecture reassignment.
- Kept empty bodies from replacing saved text, returned update metadata for in-place card refresh, and redirected direct non-Ajax edit-page visits back to Notes.
- Added a six-second delayed delete with Undo, CSRF-protected POST, and keepalive handling when leaving the page. No model, migration, or database changes were made.
- Added `NoteKeepTests` for the card UI, owner-only updates and moves, mismatched/foreign selections, unchanged saves, empty body rejection, and owner-only deletion.
- Validation: 14 focused Notes tests passed and all 114 planner tests pass. JavaScript syntax could not be checked with Node because Node is not installed in this environment; no model, migration, or stored-data changes were made.

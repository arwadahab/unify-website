# Development history

## 2026-12-14 — Logo and red-and-white sign-in pages

- Added the team's Unify logo as transparent PNGs in `planner/static/planner/img/`: full logo (`unify-logo.png`, `unify-logo-white.png`), logo without the tagline for small places (`unify-wordmark.png`, `unify-wordmark-white.png`), and the app icon (`unify-icon.png`). They were converted from the original JPG files with Windows' built-in .NET `System.Drawing`; no library was added.
- The logo now appears in the sign-in navbar, the login and sign-up card, the footer, and the app sidebar. Every page uses the icon as its favicon.
- Login and sign-up share `registration/_auth_header.html` and `_auth_footer.html` instead of repeating the markup.
- Replaced the gray sign-in background with a white-to-pink gradient, gave the card a maroon top border and 16px radius, switched the font to Inter, and stopped Chrome's blue autofill color on inputs.
- Added `BrandingTests` (3 tests). Validation: all 149 planner tests pass.
- Follow-up at Youssef's request: the sidebar keeps the old brand layout and sizes, a 38px icon (now the logo symbol `unify-mark.png`) and the "Unify" text in Inter 18px/800 with "fy" in maroon. Dashboard deadline, task and note titles are back to their earlier size (11px bold, 10px in tasks, details 10px). Rows no longer force a 92px height, so each title sits right above its details.

- Sign-in footer: removed Contact Us, Follow Us (social icons) and Help, and the unused social-icon styles. The footer now has the logo, an About paragraph about the project, and a plain-text Features list (no links). It is three columns on desktop and one on phones. The `#about` and `#features` ids let the navbar's Features link scroll there.

## 2026-12-14 — Date picker time stepper

- Replaced the native time input in the date picker with hour and minute steppers (minutes in steps of 5) and AM/PM buttons. The default time stays 11:59 PM.
- Fixed the Clear, Today and Done buttons, which never responded because their empty `data-` values are falsy in JavaScript.
- The picker panel now scrolls fully into view when it opens inside a dialog.

## 2026-12-14 — Reminder notifications

- Added `planner/reminder_utils.py`. A reminder is due from `start - remind_before_minutes` until the start. Weekly lectures use their next occurrence; assessments must be pending and not yet due. Queries are user-scoped and use the shared current-term helper.
- Added the login-required JSON endpoint `/reminders/due/` and `reminders.js`, which every signed-in page loads. It checks every minute, shows each reminder once as an in-app card, and sends a browser notification when permission is granted. Shown keys are kept in localStorage (the last 200).
- Added a Reminders card to Settings with an "Enable browser notifications" button and the permission status.
- Added `ReminderTests` (10 tests): window boundaries, next-week lectures, one-day-before reminders, other terms, mixed-case terms, done and overdue assessments, two-user isolation, the JSON endpoint, and the script on pages.
- Validation: `manage.py check` is clean, no model changes were detected, and all 146 planner tests pass. No migration was created or run.

## 2026-12-13 — Dashboard deadline and task countdown rows

- Redesigned dashboard deadline and pending-task rows with bold single-line titles, separated due-date/subject/note fields, type/weight or priority pills, and fixed-width urgency countdown chips; removed the dashboard file-icon box.
- Added the shared `time_left_label()` rules for server-rendered countdowns, timezone-offset `data-due` values, and the dashboard-only deferred `countdown.js` refresh on a 30-second interval and tab visibility changes.
- Added fixed-date regression tests for boundaries, Cairo offsets, field separation, task ordering, ownership, pending/done filtering, and empty due dates. No models, migrations, or database data were changed.
- Validation: baseline planner suite passed 133 tests; focused DashboardTests passed 9 tests after the redesign.

## 2026-12-13 — Lecture, section, and lab class types

- Confirmed Lecture had no type field and added one additive `kind` field with Lecture as the default; created migration `planner.0010_lecture_kind` without applying it to `db.sqlite3`.
- Added a Type selector to the existing create/edit form, type-aware dialog titles, and compact per-type Schedule badges. Existing owner checks, current-term subject choices, conflict detection, and delete routes continue to use the same Lecture records.
- Updated the Dashboard's class list, Note lecture choices and labels, Subject detail heading, and user export to show or preserve the class type. Settings still counts all user Lecture rows across terms; Subjects shows no per-subject lecture count.
- Validation: baseline planner suite passed 130 tests before changes. Post-change validation results are recorded after implementation.

## 2026-12-13 — Student code account identity

- Added nullable one-to-one `UserProfile.code` and additive migration `planner.0009_userprofile`; the migration contains only `CreateModel` and was not applied to `db.sqlite3`.
- Added one shared student-code normalizer/validator: trim, uppercase, 3–32 ASCII letters/digits/hyphens/underscores, case-insensitive uniqueness, and cross-checks against other users' usernames.
- Changed sign-up to collect first/last name, code, username, and password confirmation, creating the user and profile atomically without changing existing email values.
- Added username-or-code authentication after ModelBackend, safe empty-code reads, and code display in the topbar and Settings profile; Settings lets existing users add a code once, then locks it.
- Added account-flow regression tests and documented the email-based password-reset limitation.
- Validation: baseline planner suite passed 120 tests; focused account tests pass 17 tests; all 127 planner tests pass after the change. Migration consistency check reports no model changes missing from migrations. No production migration or data update was run.

## 2026-12-13 — Fix Notes Add dialog trigger

- Corrected the Add note handler to select the existing `#note-add-content` container, matching the Notes dialog markup and preventing a null-element error before `showModal()`.
- Added an empty-state regression test for the Add trigger, dialog/container, and Notes script; updated a stale Subjects badge assertion to reflect the separately requested removal of the visible “All terms” caption.
- Validation: all 118 planner tests pass, the new empty-state test passes, and `node --check planner/static/planner/js/note_dialog.js` passes. No model, migration, or database changes were made.

## 2026-12-13 — Cumulative credit-hours badge

- Replaced the Subjects header's subject-count badge with the signed-in user's database-aggregated total of related `Course.credits` across all terms; term tab counts remain subject counts.
- Added an accessible total label, an “All terms” caption, singular/plural wording, and compact responsive badge styling.
- Added regression coverage for term and search independence, user ownership, capitalization variants, empty users, formatting, and unchanged tab counts.
- Validation: 10 focused current-term tests pass before the full planner suite; the required NULL/empty-value case cannot be represented because `Course.credits` is a non-null positive integer field. No model, migration, or stored-data changes were made.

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

## 2026-12-19 — Current-semester Schedule tabs and exams

- Confirmed the Schedule template already had no term selector or “Current semester” quick button; removed only the dead `.schedule-term-*` / `.schedule-current-button` CSS. `?term=` was already ignored and remains ignored. No existing test asserted a removed selector, so no existing test was changed for it.
- Added one `SCHEDULE_DAYS` constant (Sunday–Thursday) used by the Schedule view, week grid and class form. The Day dropdown shows five options; the server rejects Friday/Saturday on create and edit, and legacy weekend rows get a warning instead of being silently changed. Existing Friday/Saturday rows are untouched and hidden from Schedule; today highlighting stays safe on Friday/Saturday.
- Confirmed Quizzes & Assignments has no midterm/final type, so added one additive `Exam` model (subject, kind, date, optional start/end time and room) with kind choices/labels in `Exam.Kind`. Created migration `planner.0011_exam` (CreateModel only) without applying it to `db.sqlite3`.
- Added `/schedule/midterms/` and `/schedule/finals/` beside the unchanged `/schedule/`, with Subjects-style tabs, count badges, active `aria-current`, and “Add class” / “Add exam” buttons. Exam dialog preselects the tab's type; edit/delete reuse the existing dialog and confirmation styling.
- Added `planner/exams.py` with user-scoped, case-insensitive current-term exam queries and one `exam_badges()` helper for countdown/gap labels, readable dates and time labels. Views and templates only display its output.
- Added `ScheduleCurrentTermTests` (6) and `ExamScheduleTests` (8): 5-day grid, hidden weekend rows, form validation, current-term case variants, three tabs, ownership, other-term/foreign subjects, invalid kind/times, tab filtering, fixed-date helper cases, card badges and empty states.
- Read-only audit of `db.sqlite3`: 0 Friday/Saturday lectures, 0 other-term lectures, 28 other-term subjects; nothing currently becomes uneditable. Other features that still include weekend lectures were left unchanged pending a decision.
- Validation: baseline `manage.py test planner` passed 149 tests; final suite passes 163 tests; `manage.py check` is clean; `node --check` passes for the new exam dialog script. No production migration, data rewrite, or `db.sqlite3` change was run.

## 2026-12-20 — Schedule follow-ups (Fri/Sat scope, dashboard exams, exam reminders)

- Hid Friday/Saturday lectures from schedule-facing surfaces outside the Schedule page: dashboard today's classes, lecture reminders/conflict checks, Notes lecture selectors, subject detail class lists, Settings schedule counts, and user export. Added `visible_lectures_for_term()` / `SCHEDULE_DAYS` filtering; existing Fri/Sat rows remain stored and unchanged.
- Added a Dashboard "Upcoming exams" card (`planner/_dashboard_exams.html` + `get_upcoming_exams()` / `build_dashboard_context()`), showing the next current-term midterm and next final separately with the existing countdown badge pattern.
- Added exam reminders. Because `Exam` had no reminder field, added additive nullable `remind_before_minutes` (same choices as lectures) and regenerated unapplied `planner/migrations/0011_exam.py` to include it; no migration was applied and `db.sqlite3` was not changed. Exam reminders fire only when an exam has a start time.
- Added/updated tests for dashboard upcoming exams, exam reminders, and Fri/Sat hiding on dashboard/reminders. Validation: `./venv/bin/python manage.py test planner` passes (168 tests); `manage.py check` clean.

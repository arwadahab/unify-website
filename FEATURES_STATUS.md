# Features status

| Feature | Status | Notes |
| --- | --- | --- |
| Dashboard | Live | Current-term lectures, deadlines, overdue count, and recent notes plus cumulative GPA and pending tasks are built from the signed-in user's data on each request. |
| Dashboard countdown rows | Live | Upcoming quiz/assignment deadlines and pending tasks use structured date/countdown rows with live 30-second urgency updates; due values are rendered with Africa/Cairo offsets and remain readable without JavaScript. |
| Schedule classes | Implemented; migration pending | Lectures, sections, and labs share the user-scoped Schedule, conflict checks, and Dashboard class list. Apply migration `planner.0010_lecture_kind` to store type values; existing rows default to Lecture. |
| Current semester | Live | Current-term selection and term matching are case-insensitive at read time; new subject terms are stored canonically without rewriting existing data. |
| Subjects credit-hours badge | Live | The Subjects header shows the signed-in user's cumulative `Course.credits` across all terms; term tabs continue to show subject counts. |
| Assessment dialog | Live | Type selection uses accessible radio cards; create/edit forms share the styled scrollable dialog and validate required assessment types. |
| Notes | Implemented; migration pending | Keep-style masonry cards, subject headings, title/body autosave popup, separate subject/lecture Move panel, delayed-delete Undo, filters, and existing create/delete flows are ready. The Add note dialog trigger works in the empty state. Apply migration `0008_note` before using Notes. No schema fields were added for Keep metadata. |
| Settings | Implemented; migration pending | Profile editing for names and one-time student code, account overview, password changes, user-only JSON export, semester information, and confirmed self-service account deletion are available. Apply `planner.0009_userprofile` before using student codes. |
| Account | Implemented; migration pending | Sign-up collects names, username, and student code; login accepts username or code. Existing email data remains stored. Staff and superuser account deletion is blocked. Apply `planner.0009_userprofile` before using student codes. |
| Reminders | Live | Current-term lectures/sections/labs and pending quizzes/assignments with a reminder time show an in-app card while Unify is open, plus a browser notification once the user enables it in Settings. The browser checks `/reminders/due/` every minute; shown reminders are remembered per browser (localStorage). No model or migration changes. Tasks have no reminder field. |

# Features status

| Feature | Status | Notes |
| --- | --- | --- |
| Dashboard | Live | Current-term lectures, deadlines, overdue count, and recent notes plus cumulative GPA and pending tasks are built from the signed-in user's data on each request. |
| Current semester | Live | Current-term selection and term matching are case-insensitive at read time; new subject terms are stored canonically without rewriting existing data. |
| Assessment dialog | Live | Type selection uses accessible radio cards; create/edit forms share the styled scrollable dialog and validate required assessment types. |
| Notes | Implemented; migration pending | Keep-style masonry cards, subject headings, title/body autosave popup, separate subject/lecture Move panel, delayed-delete Undo, filters, and existing create/delete flows are ready. Apply migration `0008_note` before using Notes. No schema fields were added for Keep metadata. |
| Settings | Live | Profile editing with case-insensitive unique email validation, password changes, account overview, user-only JSON export, semester information, and confirmed self-service account deletion are available. |
| Account | Live | Students can update profile/security, export their account data, and delete their own account; staff and superuser deletion is blocked. |

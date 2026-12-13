# Features status

| Feature | Status | Notes |
| --- | --- | --- |
| Dashboard | Live | Lectures, cumulative GPA, upcoming deadlines, overdue count, and pending tasks are built from the signed-in user's current data on each request. |
| Assessment dialog | Live | Type selection uses accessible radio cards; create/edit forms share the styled scrollable dialog and validate required assessment types. |
| Notes | Implemented; migration pending | Subject and lecture notes, filters, CRUD drawer, schedule counts, subject detail notes, and dashboard recent notes are ready. Apply migration `0008_note` before using Notes. |
| Settings | Live | Profile editing with case-insensitive unique email validation, password changes, account overview, user-only JSON export, semester information, and confirmed self-service account deletion are available. |
| Account | Live | Students can update profile/security, export their account data, and delete their own account; staff and superuser deletion is blocked. |

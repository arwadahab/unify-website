# Database schema additions

## Notes (`planner_note`)

Migration `0008_note` adds the Notes table. Each note belongs to an authenticated user and a subject. Migration `0014_note_subject_optional` makes the subject optional: a note without one is a general note, and it cannot reference a lecture. A note may optionally reference a lecture from its own subject. Deleting a user or subject deletes their notes; deleting a lecture clears the note's lecture reference and preserves the note.

| Field | Type | Null / default | Relationship or constraint |
| --- | --- | --- | --- |
| `id` | BigAutoField | Primary key | — |
| `user_id` | Foreign key | Required | Auth user; `CASCADE`, related name `notes` |
| `subject_id` | Foreign key | Optional | Subject (empty for general notes); `CASCADE`, related name `notes` |
| `lecture_id` | Foreign key | Optional | Lecture; `SET_NULL`, related name `notes` |
| `title` | CharField(150) | Blank allowed | — |
| `body` | TextField | Required | Plain text |
| `created_at` | DateTimeField | Auto-created | — |
| `updated_at` | DateTimeField | Auto-updated | — |

Default ordering is newest `updated_at`, then newest primary key. Index: `(user_id, subject_id, updated_at)`.

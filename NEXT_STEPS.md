# Next steps

## Phase B proposal: per-user term configuration

This section is a design proposal only. It does not add models, settings, or migrations.

### Proposed data

Add a `UserTermSettings` model with a one-to-one relationship to the configured auth user and fields for `current_term` (a short string), `semester_start` (date), and `semester_weeks` (positive small integer). Keep these values per user; do not change `unify/settings.py` in the proposal implementation until the fallback path is covered.

### Runtime behavior and files

- Change `planner.terms.current_term()` to accept an optional user. With a user, read their saved value when present; otherwise return `settings.CURRENT_TERM`. Existing no-argument calls continue to use the global fallback during rollout.
- Update the sidebar context processor to pass `request.user` to `current_term()` and use that user's start date and week count, falling back to `SEMESTER_START` and `SEMESTER_WEEKS` for anonymous users or users without settings.
- Add a Settings form and section for term, start date, and weeks, saving only the signed-in user's row. Update term-sensitive views/forms that currently call `current_term()` or use global semester values to pass the request user.
- Likely files: `planner/models.py`, `planner/terms.py`, `planner/context_processors.py`, `planner/forms.py`, `planner/views.py`, `planner/urls.py`, `planner/templates/planner/settings.html`, `planner/static/planner/css/settings.css`, and `planner/tests.py`, plus one migration and schema/status documentation.

### Existing term capitalization

Treat values such as `fall 2027` and `Fall 2027` as equivalent only for comparison and lookup. Preserve the original stored value until a reviewed normalization step. Before migrating, run a read-only audit of distinct term strings and case-insensitive duplicates. Normalize recognized season names to the canonical display form (`Fall 2027`) only where no conflicting subjects or user choices would be merged; retain unknown terms unchanged and report collisions for manual review. Never merge or reassign subjects silently.

### Migration plan

1. Back up the production database and audit term strings, per-user subject terms, and global semester settings.
2. Add the one-to-one settings table with fields initially nullable or otherwise safely defaulted, and a data migration that creates a row only when a user can be mapped without ambiguity. Keep global fallback active for all missing rows.
3. Deploy the fallback-aware code, then let users save preferences through Settings.
4. After verifying coverage and collisions, consider tightening nullability in a later migration. Remove global settings only after every remaining consumer has a user-aware path and rollback has been tested.

### Risks and tests

Risks include capitalization variants that split term filters, users with no subjects, global semester dates that do not reflect individual calendars, and views or background-independent helpers that lack a user argument. Test fallback behavior, saved per-user values, isolation between two users, anonymous sidebar behavior, mixed-case legacy terms, collision reporting, term selection/order, and every schedule/dashboard/GPA/subject path that consumes semester settings. Test migrations from both empty and populated databases and verify rollback before deployment.

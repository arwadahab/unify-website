# How to add a new dashboard card

1. Add one small `get_<card>(user)` function in `planner/dashboard_utils.py` and include its result in `build_dashboard_context(user)`. Scope every query to that user and reuse the existing feature helpers.
2. Create a template partial at `planner/templates/planner/_dashboard_<card>.html` for the card markup.
3. Include that partial from `planner/templates/planner/dashboard.html`.

## Current semester rule

- Use `current_term()`, `is_current_term()`, and `filter_term_queryset()` from `planner/terms.py` for current-term behavior.
- Scope every subject, lecture, assessment, and note query to the signed-in user, then match legacy term labels case-insensitively through the shared queryset helper (`term__iexact`). Never compare term strings with `==` or use an exact-case term filter.
- Canonicalize term strings when creating or editing records. Treat existing capitalization variants as equivalent at read time; do not rewrite stored rows as part of normal page requests.

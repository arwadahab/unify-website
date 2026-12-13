# How to add a new dashboard card

1. Add one small `get_<card>(user)` function in `planner/dashboard_utils.py` and include its result in `build_dashboard_context(user)`. Scope every query to that user and reuse the existing feature helpers.
2. Create a template partial at `planner/templates/planner/_dashboard_<card>.html` for the card markup.
3. Include that partial from `planner/templates/planner/dashboard.html`.

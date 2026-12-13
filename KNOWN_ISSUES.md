# Known issues

## KI-08 — Notes migration requires manual application

The Notes feature depends on additive migration `planner.0008_note`. It has not been applied to `db.sqlite3`; back up the database and run `python manage.py migrate` when ready. No migration command has been run against the project database during development. The Settings overview and export include notes when the Note model is available.

## KI-09 — Duplicate email addresses can differ by case

Resolved for the Settings profile form and account sign-up: both reject another account's email using a case-insensitive comparison while allowing the signed-in user's existing email. This validation currently applies to these two form paths.

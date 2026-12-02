"""Create the read-only role used by dashboards embedded in the FCAE website.

"FCAE Embedded" = Superset's Gamma role (view dashboards and charts, no editing or SQL Lab)
plus read access to the "FCAE Cube" database. Guest tokens get this role, limited to the
dashboards named in each token. Safe to re-run.

Usage: make superset-embed (runs inside Superset's app context)
"""
from __future__ import annotations

from superset.app import create_app

ROLE = "FCAE Embedded"
DATABASE = "FCAE Cube"


def main() -> None:
    app = create_app()
    with app.app_context():
        from superset import db, security_manager as sm
        from superset.models.core import Database

        if app.config["GUEST_ROLE_NAME"] != ROLE:
            raise SystemExit(f"GUEST_ROLE_NAME in superset_config.py must be {ROLE!r}")
        database = db.session.query(Database).filter_by(database_name=DATABASE).one_or_none()
        if database is None:
            raise SystemExit(f'No database "{DATABASE}": run make superset-cube first')
        role = sm.find_role(ROLE) or sm.add_role(ROLE)
        access = sm.add_permission_view_menu("database_access", database.perm)
        role.permissions = list({*sm.find_role("Gamma").permissions, access})
        db.session.commit()
        print(f'Role "{ROLE}": {len(role.permissions)} permissions, reads database "{DATABASE}"')


if __name__ == "__main__":
    main()

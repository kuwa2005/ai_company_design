"""Add org_units / org_roles / org_history (動的組織) — revision 0003.

The application creates these tables with ``create_all`` at start-up, so
``alembic upgrade`` is optional for SQLite users; this revision keeps the
alembic history honest and is idempotent.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0003_dynamic_org"
down_revision = "0002_task_org_units"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    have = set(sa.inspect(bind).get_table_names())
    if "projects" not in have:
        return  # fresh DB: the app creates every table
    from ai_company.db.models import OrgHistory, OrgRole, OrgUnit

    for model in (OrgUnit, OrgRole, OrgHistory):
        if model.__tablename__ not in have:
            model.__table__.create(bind)


def downgrade() -> None:
    have = set(sa.inspect(op.get_bind()).get_table_names())
    for name in ("org_history", "org_roles", "org_units"):
        if name in have:
            op.drop_table(name)

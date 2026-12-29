"""The role replaces is_superuser, and only an approver has a level

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # is_superuser was what gave the power. A role "administrator" without it is
    # left from a demotion, and would give the power back
    op.execute(
        "UPDATE \"user\" SET role = 'sender' "
        "WHERE role = 'administrator' AND NOT is_superuser"
    )
    op.execute("UPDATE \"user\" SET role = 'administrator' WHERE is_superuser")
    op.execute("UPDATE \"user\" SET approval_level = NULL WHERE role <> 'approver'")
    # A level would be a new right: an administrator chooses it afterwards
    op.execute(
        "UPDATE \"user\" SET role = 'sender' "
        "WHERE role = 'approver' AND approval_level IS NULL"
    )
    op.drop_constraint("ck_user_approval_level", "user", type_="check")
    op.create_check_constraint(
        "ck_user_approval_level",
        "user",
        "(role = 'approver' AND approval_level IS NOT NULL "
        "AND approval_level IN (1, 2)) "
        "OR (role <> 'approver' AND approval_level IS NULL)",
    )
    op.drop_column("user", "is_superuser")


def downgrade() -> None:
    op.add_column(
        "user",
        sa.Column(
            "is_superuser", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.alter_column("user", "is_superuser", server_default=None)
    op.execute("UPDATE \"user\" SET is_superuser = true WHERE role = 'administrator'")
    op.drop_constraint("ck_user_approval_level", "user", type_="check")
    op.create_check_constraint(
        "ck_user_approval_level", "user", "approval_level IN (1, 2)"
    )

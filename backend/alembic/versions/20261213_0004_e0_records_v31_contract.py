"""Track E0: Add nullable v31_contract_json Expand column to verification_records (ADR-04).

Atomic single-object Expand migration (zero destructive DDL).
"""

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "20261213_0004"
down_revision = "20261213_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not context.is_offline_mode():
        bind = op.get_bind()
        cols = {c["name"] for c in inspect(bind).get_columns("verification_records")}
        if "v31_contract_json" in cols:
            return
    op.add_column(
        "verification_records",
        sa.Column("v31_contract_json", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("verification_records", "v31_contract_json")

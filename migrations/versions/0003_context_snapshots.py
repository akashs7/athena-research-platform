"""Store captured external context as one JSONB object per observation."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("context_snapshots"):
        op.create_table(
            "context_snapshots",
            sa.Column("trading_day", sa.Date(), primary_key=True),
            sa.Column("observed_at", sa.DateTime(timezone=True), primary_key=True),
            sa.Column("payload", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        )


def downgrade():
    op.drop_table("context_snapshots")

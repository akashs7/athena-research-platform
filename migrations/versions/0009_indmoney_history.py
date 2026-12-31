"""Isolated historical OHLCV snapshots."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("indmoney_history_1m"):
        op.create_table("indmoney_history_1m",
            sa.Column("trading_day", sa.Date(), primary_key=True),
            sa.Column("instrument", sa.String(64), primary_key=True),
            sa.Column("digest", sa.String(64), primary_key=True),
            sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("candles", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
            sa.Column("audit", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False))


def downgrade():
    op.drop_table("indmoney_history_1m")

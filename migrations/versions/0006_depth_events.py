"""Groww callback archive."""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("groww_depth_events"):
        op.create_table("groww_depth_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("token", sa.String(32), nullable=False),
            sa.Column("symbol", sa.String(64), nullable=False),
            sa.Column("event_at", sa.DateTime(timezone=True)),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("raw_payload", sa.LargeBinary(), nullable=False))
        op.create_index("ix_groww_depth_events_received_at", "groww_depth_events", ["received_at"])


def downgrade():
    op.drop_table("groww_depth_events")

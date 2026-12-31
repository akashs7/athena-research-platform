"""Independent option depth messages."""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("indmoney_depth_events"):
        op.create_table("indmoney_depth_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("token", sa.String(32), nullable=False),
            sa.Column("contract", sa.String(96), nullable=False),
            sa.Column("sent_at", sa.DateTime(timezone=True)),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("raw_payload", sa.LargeBinary(), nullable=False))
        op.create_index("ix_indmoney_depth_events_received_at", "indmoney_depth_events", ["received_at"])


def downgrade():
    op.drop_table("indmoney_depth_events")

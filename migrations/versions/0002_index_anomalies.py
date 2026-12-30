"""Archive invalid NIFTY snapshots independently of replay data."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    # The standalone recorder may have created this table before Alembic runs.
    if sa.inspect(op.get_bind()).has_table("index_anomalies"):
        return
    op.create_table(
        "index_anomalies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_at", sa.DateTime(timezone=True)),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("retried", sa.Boolean(), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("response", sa.JSON(none_as_null=True)),
        sa.Column("raw_payload", sa.LargeBinary()),
    )
    op.create_index("ix_index_anomalies_observed_at", "index_anomalies", ["observed_at"])


def downgrade():
    op.drop_table("index_anomalies")

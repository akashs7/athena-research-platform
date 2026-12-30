"""Independent market snapshots, separate from the trading feed."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("broker_snapshots"):
        document = sa.JSON().with_variant(JSONB(), "postgresql")
        op.create_table("broker_snapshots",
            sa.Column("source", sa.String(32), primary_key=True),
            sa.Column("observed_at", sa.DateTime(timezone=True), primary_key=True),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("snapshot", document, nullable=False),
            sa.Column("response", document, nullable=False))


def downgrade():
    op.drop_table("broker_snapshots")

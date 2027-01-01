"""Receipt-stamped NIFTY 50 constituent observations."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012"
down_revision = "0011"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("indmoney_constituents"):
        op.create_table("indmoney_constituents",
            sa.Column("minute", sa.DateTime(timezone=True), primary_key=True),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("roster_digest", sa.String(64), nullable=False),
            sa.Column("snapshot", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False))


def downgrade():
    op.drop_table("indmoney_constituents")

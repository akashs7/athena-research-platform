"""INDmoney research-only NIFTY option chain observations."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("indmoney_research_chains"):
        op.create_table("indmoney_research_chains",
            sa.Column("minute", sa.DateTime(timezone=True), primary_key=True),
            sa.Column("expiry", sa.Date(), primary_key=True),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("snapshot", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False))


def downgrade():
    op.drop_table("indmoney_research_chains")

"""Archive article versions independently of the trading context."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("article_versions"):
        op.create_table("article_versions",
            sa.Column("trading_day", sa.Date(), primary_key=True),
            sa.Column("observed_at", sa.DateTime(timezone=True), primary_key=True),
            sa.Column("story_id", sa.String(64), primary_key=True),
            sa.Column("payload", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False))


def downgrade():
    op.drop_table("article_versions")

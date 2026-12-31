"""Persist the additional minute-bar indicators without rewriting old vectors."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("feature_vectors")
    if not any(c["name"] == "research_technical" for c in columns):
        op.add_column("feature_vectors", sa.Column("research_technical", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("feature_vectors", "research_technical")

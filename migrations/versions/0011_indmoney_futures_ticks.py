"""Raw NIFTY futures price feed and reported open interest."""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("indmoney_futures_ticks"):
        op.create_table("indmoney_futures_ticks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("contract", sa.String(32), nullable=False),
            sa.Column("token", sa.String(32), nullable=False),
            sa.Column("oi", sa.BigInteger()),
            sa.Column("volume", sa.BigInteger()),
            sa.Column("ltp", sa.Float()),
            sa.Column("last_trade_at", sa.DateTime(timezone=True)),
            sa.Column("sent_at", sa.DateTime(timezone=True)),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("written_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("raw_payload", sa.LargeBinary(), nullable=False))
        op.create_index("ix_indmoney_futures_ticks_received_at", "indmoney_futures_ticks", ["received_at"])


def downgrade():
    op.drop_table("indmoney_futures_ticks")

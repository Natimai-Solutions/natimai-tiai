"""Verified wake relays (plan-lecture-annuaire.md §4.2, L4)

``machines.last_client_ip`` / ``last_client_ip_at``: the source address the
server last saw a poste's heartbeat come from — its own observation, beside
the address the agent declares. ``commands.relay_verified``: whether the
relay that took a wake was one the server could place on the target's site
(NULL: nothing could be checked).

Revision ID: 0064_relay_verification
Revises: 0063_email_outbox_html
Create Date: 2026-12-10

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0064_relay_verification"
down_revision: str | None = "0063_email_outbox_html"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "machines", sa.Column("last_client_ip", sa.String(length=45), nullable=True)
    )
    op.add_column(
        "machines",
        sa.Column("last_client_ip_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("commands", sa.Column("relay_verified", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("commands", "relay_verified")
    op.drop_column("machines", "last_client_ip_at")
    op.drop_column("machines", "last_client_ip")

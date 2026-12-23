"""Assets: the date a piece of equipment was put in service

``assets.commissioning_date``: what its age counts from, ahead of the
purchase date — a poste bought in June and unboxed in September, or handed
down from another site, is as old as its use.

Revision ID: 0065_asset_commissioning_date
Revises: 0064_relay_verification
Create Date: 2026-12-22

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0065_asset_commissioning_date"
down_revision: str | None = "0064_relay_verification"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "assets", sa.Column("commissioning_date", sa.Date(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("assets", "commissioning_date")

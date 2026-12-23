"""Assets: peripherals of a poste, physical condition, detected screens

``assets.host_machine_id``: the poste an equipment is plugged into (a poste
has any number; ``machine_id`` stays the poste's own asset). ``condition``:
the physical state, beside the status. ``manufacture_year`` and
``detected_at``: what an agent read off a screen's EDID, and when it last saw
it connected.

Revision ID: 0066_asset_peripherals
Revises: 0065_asset_commissioning_date
Create Date: 2026-12-23

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0066_asset_peripherals"
down_revision: str | None = "0065_asset_commissioning_date"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("host_machine_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_assets_host_machine_id",
        "assets",
        "machines",
        ["host_machine_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_assets_host_machine_id", "assets", ["host_machine_id"])
    op.add_column(
        "assets", sa.Column("condition", sa.String(length=20), nullable=True)
    )
    op.add_column("assets", sa.Column("manufacture_year", sa.Integer(), nullable=True))
    op.add_column(
        "assets", sa.Column("detected_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("assets", "detected_at")
    op.drop_column("assets", "manufacture_year")
    op.drop_column("assets", "condition")
    op.drop_index("ix_assets_host_machine_id", table_name="assets")
    op.drop_constraint("fk_assets_host_machine_id", "assets", type_="foreignkey")
    op.drop_column("assets", "host_machine_id")

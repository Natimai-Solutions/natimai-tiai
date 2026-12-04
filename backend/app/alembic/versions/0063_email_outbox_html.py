"""The formatted alternative of a queued mail

``email_outbox.html``: the mail's HTML version, sent beside its plain text.
NULL on the rows queued before this revision: they leave as plain text.

Revision ID: 0063_email_outbox_html
Revises: 0062_attachments_procedures
Create Date: 2026-12-04

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0063_email_outbox_html"
down_revision: str | None = "0062_attachments_procedures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("email_outbox", sa.Column("html", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("email_outbox", "html")

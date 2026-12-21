"""gift_card payment method type; un-hide every payment method

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-21 10:00:00
"""
from collections.abc import Sequence

from alembic import op


revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ADD VALUE cannot run inside a transaction block on older Postgres and the new value
    # can't be used in the same transaction anyway, so commit it on its own.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE payment_method_type ADD VALUE IF NOT EXISTS 'gift_card'")
    op.execute('UPDATE payment_methods SET is_active = true')  # the UI no longer hides methods


def downgrade() -> None:
    op.execute("UPDATE payment_methods SET type = 'other' WHERE type = 'gift_card'")
    op.execute('ALTER TYPE payment_method_type RENAME TO payment_method_type_old')
    op.execute("CREATE TYPE payment_method_type AS ENUM ('credit_card', 'upi', 'other')")
    op.execute(
        'ALTER TABLE payment_methods ALTER COLUMN type TYPE payment_method_type '
        'USING type::text::payment_method_type'
    )
    op.execute('DROP TYPE payment_method_type_old')

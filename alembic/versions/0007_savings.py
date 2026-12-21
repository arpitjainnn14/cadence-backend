"""Savings pots and entries, gift card balance, IOU-pot link, cash plans

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-21 14:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'savings_pots',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('place', sa.String(), nullable=True),
        sa.Column('color', sa.String(), nullable=True),
        sa.Column('target', sa.Numeric(12, 2), nullable=True),
        sa.Column('sort', sa.Integer(), server_default=sa.text('0'), nullable=False),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('target IS NULL OR target > 0', name='ck_savings_pots_target_positive'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('uq_savings_pots_name_lower', 'savings_pots', [sa.text('lower(name)')], unique=True)
    op.create_table(
        'pot_entries',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('pot_id', sa.Uuid(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('happened_on', sa.Date(), nullable=False),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('iou_repayment_id', sa.Uuid(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('amount <> 0', name='ck_pot_entries_amount_nonzero'),
        sa.ForeignKeyConstraint(['pot_id'], ['savings_pots.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['iou_repayment_id'], ['iou_repayments.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('iou_repayment_id'),
    )
    op.create_index('ix_pot_entries_pot_id', 'pot_entries', ['pot_id'])
    op.add_column('iou_items', sa.Column('savings_pot_id', sa.Uuid(), nullable=True))
    op.create_foreign_key(
        'fk_iou_items_savings_pot_id', 'iou_items', 'savings_pots', ['savings_pot_id'], ['id'], ondelete='SET NULL'
    )
    op.create_index('ix_iou_items_savings_pot_id', 'iou_items', ['savings_pot_id'])
    op.add_column('payment_methods', sa.Column('balance', sa.Numeric(12, 2), nullable=True))
    op.create_check_constraint(
        'ck_payment_methods_balance_gift_card', 'payment_methods', "balance IS NULL OR type = 'gift_card'"
    )


def downgrade() -> None:
    op.drop_index('ix_iou_items_savings_pot_id', table_name='iou_items')
    op.drop_constraint('fk_iou_items_savings_pot_id', 'iou_items', type_='foreignkey')
    op.drop_column('iou_items', 'savings_pot_id')
    op.drop_constraint('ck_payment_methods_balance_gift_card', 'payment_methods', type_='check')
    op.drop_column('payment_methods', 'balance')
    op.drop_table('pot_entries')
    op.drop_table('savings_pots')

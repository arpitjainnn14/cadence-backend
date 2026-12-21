"""IOUs: people, items, repayments and due-date reminder log

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-21 12:00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

direction = postgresql.ENUM('they_owe', 'i_owe', name='iou_direction', create_type=False)


def upgrade() -> None:
    direction.create(op.get_bind(), checkfirst=True)
    op.create_table(
        'iou_people',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('uq_iou_people_name_lower', 'iou_people', [sa.text('lower(name)')], unique=True)
    op.create_table(
        'iou_items',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('person_id', sa.Uuid(), nullable=False),
        sa.Column('direction', direction, nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('happened_on', sa.Date(), nullable=False),
        sa.Column('due_on', sa.Date(), nullable=True),
        sa.Column('payment_method_id', sa.Uuid(), nullable=True),
        sa.Column('destination', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('amount > 0', name='ck_iou_items_amount_positive'),
        sa.ForeignKeyConstraint(['person_id'], ['iou_people.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['payment_method_id'], ['payment_methods.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_iou_items_person_id', 'iou_items', ['person_id'])
    op.create_index('ix_iou_items_due_on', 'iou_items', ['due_on'])
    op.create_table(
        'iou_repayments',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('item_id', sa.Uuid(), nullable=False),
        sa.Column('amount', sa.Numeric(12, 2), nullable=False),
        sa.Column('paid_on', sa.Date(), nullable=False),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('amount > 0', name='ck_iou_repayments_amount_positive'),
        sa.ForeignKeyConstraint(['item_id'], ['iou_items.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_iou_repayments_item_id', 'iou_repayments', ['item_id'])
    op.create_table(
        'iou_reminder_log',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('item_id', sa.Uuid(), nullable=False),
        sa.Column('due_on', sa.Date(), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['item_id'], ['iou_items.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('item_id', 'due_on', name='uq_iou_reminder_log_item_due'),
    )


def downgrade() -> None:
    op.drop_table('iou_reminder_log')
    op.drop_table('iou_repayments')
    op.drop_table('iou_items')
    op.drop_table('iou_people')
    direction.drop(op.get_bind(), checkfirst=True)

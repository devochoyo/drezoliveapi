"""add gift items (flower, crown, rocket, ring) with admin-set prices

Revision ID: e5b1c8d2f406
Revises: d4e9a7b3c115
Create Date: 2026-12-05 00:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e5b1c8d2f406'
down_revision = 'd4e9a7b3c115'
branch_labels = None
depends_on = None


def upgrade():
    gift_items = op.create_table('gift_items',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=30), nullable=False),
    sa.Column('name', sa.String(length=40), nullable=False),
    sa.Column('flower_cost', sa.Integer(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('sort_order', sa.Integer(), nullable=False),
    sa.CheckConstraint('flower_cost >= 1', name='ck_gift_item_cost_positive'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code')
    )
    # The standard items. Every price starts equal to the flower (1 flower); admins change it later.
    op.bulk_insert(gift_items, [
        {'code': 'flower', 'name': 'Flower', 'flower_cost': 1, 'is_active': True, 'sort_order': 0},
        {'code': 'golden_crown', 'name': 'Golden Crown', 'flower_cost': 1, 'is_active': True, 'sort_order': 1},
        {'code': 'love_rocket', 'name': 'Love Rocket', 'flower_cost': 1, 'is_active': True, 'sort_order': 2},
        {'code': 'diamond_ring', 'name': 'Diamond Ring', 'flower_cost': 1, 'is_active': True, 'sort_order': 3},
    ])

    with op.batch_alter_table('gifts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('item_code', sa.String(length=30), server_default='flower', nullable=False))
        batch_op.add_column(sa.Column('unit_cost', sa.Integer(), server_default='1', nullable=False))


def downgrade():
    with op.batch_alter_table('gifts', schema=None) as batch_op:
        batch_op.drop_column('unit_cost')
        batch_op.drop_column('item_code')

    op.drop_table('gift_items')

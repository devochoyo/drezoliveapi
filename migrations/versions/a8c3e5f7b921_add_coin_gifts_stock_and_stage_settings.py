"""coin prices for gifts, gift stock, reports about people, featured guest

Revision ID: a8c3e5f7b921
Revises: f6a2d9b3c718
Create Date: 2026-12-17 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a8c3e5f7b921'
down_revision = 'f6a2d9b3c718'
branch_labels = None
depends_on = None

# Value of one flower in coins when this migration runs (the old coins_per_flower setting)
COINS_PER_FLOWER = "COALESCE((SELECT CAST(value AS INTEGER) FROM app_settings WHERE name = 'coins_per_flower'), 2)"


def upgrade():
    with op.batch_alter_table('gift_items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('coin_cost', sa.Integer(), server_default='2', nullable=False))
        batch_op.create_check_constraint('ck_gift_item_coin_cost_positive', 'coin_cost >= 1')
    # Keep today's prices: the old price in flowers, written in coins
    op.execute("UPDATE gift_items SET coin_cost = GREATEST(1, flower_cost * " + COINS_PER_FLOWER + ")")

    op.create_table('gift_stock',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('item_code', sa.String(length=30), nullable=False),
    sa.Column('quantity', sa.BigInteger(), server_default='0', nullable=False),
    sa.CheckConstraint('quantity >= 0', name='ck_gift_stock_non_negative'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'item_code', name='uq_gift_stock_user_item')
    )

    with op.batch_alter_table('gifts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('unit_coins', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('host_coins', sa.Integer(), server_default='0', nullable=False))

    # Earnings are now counted in coins, so what was waiting (in flowers) is written in coins
    op.execute("UPDATE wallets SET diamond_remainder = diamond_remainder * " + COINS_PER_FLOWER
               + ", host_share_remainder = host_share_remainder * " + COINS_PER_FLOWER)

    with op.batch_alter_table('live_reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reported_user_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_live_reports_reported_user', 'users', ['reported_user_id'], ['id'], ondelete='CASCADE')

    with op.batch_alter_table('live_streams', schema=None) as batch_op:
        batch_op.add_column(sa.Column('featured_user_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_live_streams_featured_user', 'users', ['featured_user_id'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('live_streams', schema=None) as batch_op:
        batch_op.drop_constraint('fk_live_streams_featured_user', type_='foreignkey')
        batch_op.drop_column('featured_user_id')

    with op.batch_alter_table('live_reports', schema=None) as batch_op:
        batch_op.drop_constraint('fk_live_reports_reported_user', type_='foreignkey')
        batch_op.drop_column('reported_user_id')

    op.execute("UPDATE wallets SET diamond_remainder = diamond_remainder / " + COINS_PER_FLOWER
               + ", host_share_remainder = host_share_remainder / " + COINS_PER_FLOWER)

    with op.batch_alter_table('gifts', schema=None) as batch_op:
        batch_op.drop_column('host_coins')
        batch_op.drop_column('unit_coins')

    op.drop_table('gift_stock')

    with op.batch_alter_table('gift_items', schema=None) as batch_op:
        batch_op.drop_constraint('ck_gift_item_coin_cost_positive', type_='check')
        batch_op.drop_column('coin_cost')

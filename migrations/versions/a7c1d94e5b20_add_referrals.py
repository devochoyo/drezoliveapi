"""add referrals

Revision ID: a7c1d94e5b20
Revises: 2e44e4211dd2
Create Date: 2026-11-16 21:10:00.000000

"""
import secrets

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a7c1d94e5b20'
down_revision = '2e44e4211dd2'
branch_labels = None
depends_on = None

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('referral_code', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('referred_by_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_users_referred_by_id'), ['referred_by_id'], unique=False)
        batch_op.create_foreign_key('fk_users_referred_by_id', 'users', ['referred_by_id'], ['id'], ondelete='SET NULL')

    # Accounts that already exist get their own referral code too
    connection = op.get_bind()
    used = set()
    for (user_id,) in connection.execute(sa.text('SELECT id FROM users')).fetchall():
        code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        while code in used:
            code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        used.add(code)
        connection.execute(
            sa.text('UPDATE users SET referral_code = :code WHERE id = :id'), {'code': code, 'id': user_id}
        )

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('referral_code', existing_type=sa.String(length=12), nullable=False)
        batch_op.create_unique_constraint('uq_users_referral_code', ['referral_code'])

    op.create_table('referral_rewards',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('referrer_id', sa.Integer(), nullable=False),
    sa.Column('referred_id', sa.Integer(), nullable=False),
    sa.Column('purchase_id', sa.Integer(), nullable=False),
    sa.Column('coins', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['purchase_id'], ['purchases.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['referred_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['referrer_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('referred_id')
    )
    with op.batch_alter_table('referral_rewards', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_referral_rewards_referrer_id'), ['referrer_id'], unique=False)


def downgrade():
    with op.batch_alter_table('referral_rewards', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_referral_rewards_referrer_id'))

    op.drop_table('referral_rewards')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_constraint('uq_users_referral_code', type_='unique')
        batch_op.drop_constraint('fk_users_referred_by_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_users_referred_by_id'))
        batch_op.drop_column('referred_by_id')
        batch_op.drop_column('referral_code')

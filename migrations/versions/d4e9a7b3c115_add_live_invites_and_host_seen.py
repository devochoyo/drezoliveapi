"""add live invites and the host heartbeat column

Revision ID: d4e9a7b3c115
Revises: c3f8b2a91d44
Create Date: 2026-12-04 00:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd4e9a7b3c115'
down_revision = 'c3f8b2a91d44'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('live_streams', schema=None) as batch_op:
        batch_op.add_column(sa.Column('host_last_seen', sa.DateTime(), nullable=True))

    op.create_table('live_invites',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('stream_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('resolved_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['stream_id'], ['live_streams.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('live_invites', schema=None) as batch_op:
        batch_op.create_index('ix_live_invites_stream_status', ['stream_id', 'status'], unique=False)
        batch_op.create_index('uq_live_invite_pending', ['stream_id', 'user_id'], unique=True,
                              postgresql_where=sa.text("status = 'pending'"))


def downgrade():
    with op.batch_alter_table('live_invites', schema=None) as batch_op:
        batch_op.drop_index('uq_live_invite_pending', postgresql_where=sa.text("status = 'pending'"))
        batch_op.drop_index('ix_live_invites_stream_status')

    op.drop_table('live_invites')

    with op.batch_alter_table('live_streams', schema=None) as batch_op:
        batch_op.drop_column('host_last_seen')

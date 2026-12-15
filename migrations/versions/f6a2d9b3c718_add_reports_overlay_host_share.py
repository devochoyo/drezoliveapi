"""add live reports, host text box, host gift share and suspension reason

Revision ID: f6a2d9b3c718
Revises: e5b1c8d2f406
Create Date: 2026-12-15 00:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f6a2d9b3c718'
down_revision = 'e5b1c8d2f406'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('suspension_reason', sa.String(length=255), nullable=True))

    with op.batch_alter_table('live_streams', schema=None) as batch_op:
        batch_op.add_column(sa.Column('overlay_text', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('overlay_x', sa.Float(), server_default='0.5', nullable=False))
        batch_op.add_column(sa.Column('overlay_y', sa.Float(), server_default='0.6', nullable=False))

    with op.batch_alter_table('wallets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('host_share_remainder', sa.Integer(), server_default='0', nullable=False))

    with op.batch_alter_table('gifts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('host_flowers', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('host_diamonds', sa.Integer(), server_default='0', nullable=False))

    op.create_table('live_reports',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('stream_id', sa.Integer(), nullable=False),
    sa.Column('reporter_id', sa.Integer(), nullable=False),
    sa.Column('host_id', sa.Integer(), nullable=False),
    sa.Column('reason', sa.String(length=30), nullable=False),
    sa.Column('details', sa.String(length=500), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('resolved_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['stream_id'], ['live_streams.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['reporter_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['host_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('live_reports', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_live_reports_stream_id'), ['stream_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_live_reports_host_id'), ['host_id'], unique=False)
        batch_op.create_index('ix_live_reports_status_created', ['status', 'created_at'], unique=False)


def downgrade():
    op.drop_table('live_reports')

    with op.batch_alter_table('gifts', schema=None) as batch_op:
        batch_op.drop_column('host_diamonds')
        batch_op.drop_column('host_flowers')

    with op.batch_alter_table('wallets', schema=None) as batch_op:
        batch_op.drop_column('host_share_remainder')

    with op.batch_alter_table('live_streams', schema=None) as batch_op:
        batch_op.drop_column('overlay_y')
        batch_op.drop_column('overlay_x')
        batch_op.drop_column('overlay_text')

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('suspension_reason')

"""Database functions for withdrawal requests."""
from extensions import db
from model.model import Withdrawal


def create_withdrawal(user_id, payment_method_id, diamonds, usd_per_diamond, usd_amount, local_currency, local_amount):
    withdrawal = Withdrawal(
        user_id=user_id,
        payment_method_id=payment_method_id,
        diamonds=diamonds,
        usd_per_diamond=usd_per_diamond,
        usd_amount=usd_amount,
        local_currency=local_currency,
        local_amount=local_amount,
        status="pending",
    )
    db.session.add(withdrawal)
    db.session.flush()
    return withdrawal


def get_withdrawal(withdrawal_id, lock=False):
    query = Withdrawal.query.filter_by(id=withdrawal_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def list_withdrawals(user_id, limit, offset):
    return (
        Withdrawal.query.filter_by(user_id=user_id)
        .order_by(Withdrawal.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def set_status(withdrawal, status, admin_note=None):
    withdrawal.status = status
    if admin_note is not None:
        withdrawal.admin_note = admin_note
    db.session.flush()

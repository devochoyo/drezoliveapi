"""Database functions for wallet transaction history."""
from extensions import db
from model.model import Transaction


def create_transaction(user_id, tx_type, asset, amount, balance_after, reference=None, description=None):
    transaction = Transaction(
        user_id=user_id,
        tx_type=tx_type,
        asset=asset,
        amount=amount,
        balance_after=balance_after,
        reference=reference,
        description=description,
    )
    db.session.add(transaction)
    db.session.flush()
    return transaction


def list_transactions(user_id, limit, offset, asset=None):
    query = Transaction.query.filter_by(user_id=user_id)
    if asset:
        query = query.filter_by(asset=asset)
    return query.order_by(Transaction.id.desc()).limit(limit).offset(offset).all()

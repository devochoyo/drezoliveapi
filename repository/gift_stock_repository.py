"""Database functions for the gifts a user owns (everything except flowers, which are in the wallet)."""
from extensions import db
from model.model import GiftStock


def get_quantity(user_id, item_code):
    row = GiftStock.query.filter_by(user_id=user_id, item_code=item_code).first()
    return row.quantity if row else 0


def change_quantity(user_id, item_code, amount):
    """The user's wallet row must already be locked by the caller, which keeps two requests apart."""
    row = GiftStock.query.filter_by(user_id=user_id, item_code=item_code).first()
    if not row:
        row = GiftStock(user_id=user_id, item_code=item_code, quantity=0)
        db.session.add(row)
    row.quantity = row.quantity + amount
    db.session.flush()
    return row.quantity


def all_for_user(user_id):
    """{item code: how many the user owns}"""
    rows = GiftStock.query.filter_by(user_id=user_id).all()
    return {row.item_code: row.quantity for row in rows}

"""Database functions for Google Play purchase records."""
from extensions import db
from model.model import Purchase


def create_purchase(user_id, product_id, purchase_token, order_id, coins):
    purchase = Purchase(
        user_id=user_id,
        product_id=product_id,
        purchase_token=purchase_token,
        order_id=order_id,
        coins=coins,
        status="completed",
    )
    db.session.add(purchase)
    db.session.flush()
    return purchase


def get_purchase_by_token(purchase_token):
    return Purchase.query.filter_by(purchase_token=purchase_token).first()


def list_purchases(user_id, limit, offset):
    return (
        Purchase.query.filter_by(user_id=user_id)
        .order_by(Purchase.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

"""Database functions for the gift items (flower, crown, rocket, ring...)."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from model.model import DEFAULT_GIFT_ITEMS, GiftItem


def ensure_defaults():
    """Makes sure the standard items exist (the migration adds them; this covers a fresh dev database)."""
    if GiftItem.query.count() > 0:
        return
    try:
        for code, name, cost, order in DEFAULT_GIFT_ITEMS:
            db.session.add(GiftItem(code=code, name=name, flower_cost=cost, sort_order=order, is_active=True))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()  # another request added them at the same moment


def list_items(only_active=True):
    query = GiftItem.query
    if only_active:
        query = query.filter_by(is_active=True)
    return query.order_by(GiftItem.sort_order, GiftItem.id).all()


def get_by_code(code):
    return GiftItem.query.filter_by(code=code).first()


def get_item(item_id):
    return db.session.get(GiftItem, item_id)

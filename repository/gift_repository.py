"""Database functions for flower gifts."""
from sqlalchemy import func

from extensions import db
from model.model import Gift


def create_gift(stream_id, sender_id, recipient_id, quantity, diamonds_earned, request_id,
                item_code="flower", unit_cost=1):
    gift = Gift(
        stream_id=stream_id,
        sender_id=sender_id,
        recipient_id=recipient_id,
        quantity=quantity,
        item_code=item_code,
        unit_cost=unit_cost,
        diamonds_earned=diamonds_earned,
        request_id=request_id,
    )
    db.session.add(gift)
    db.session.flush()
    return gift


def get_gift_by_request(sender_id, request_id):
    return Gift.query.filter_by(sender_id=sender_id, request_id=request_id).first()


def diamonds_by_recipient(stream_id):
    """{user id: diamonds that person earned from flowers during this stream} (shown on their video tile)."""
    rows = (
        db.session.query(Gift.recipient_id, func.coalesce(func.sum(Gift.diamonds_earned), 0))
        .filter(Gift.stream_id == stream_id)
        .group_by(Gift.recipient_id)
        .all()
    )
    return {recipient_id: int(total) for recipient_id, total in rows}


def diamonds_for_recipient(stream_id, recipient_id):
    total = (
        db.session.query(func.coalesce(func.sum(Gift.diamonds_earned), 0))
        .filter(Gift.stream_id == stream_id, Gift.recipient_id == recipient_id)
        .scalar()
    )
    return int(total or 0)

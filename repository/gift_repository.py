"""Database functions for flower gifts."""
from sqlalchemy import func

from extensions import db
from model.model import Gift


def create_gift(stream_id, sender_id, recipient_id, quantity, diamonds_earned, request_id,
                item_code="flower", unit_cost=1, host_flowers=0, host_diamonds=0):
    gift = Gift(
        stream_id=stream_id,
        sender_id=sender_id,
        recipient_id=recipient_id,
        quantity=quantity,
        item_code=item_code,
        unit_cost=unit_cost,
        diamonds_earned=diamonds_earned,
        host_flowers=host_flowers,
        host_diamonds=host_diamonds,
        request_id=request_id,
    )
    db.session.add(gift)
    db.session.flush()
    return gift


def get_gift_by_request(sender_id, request_id):
    return Gift.query.filter_by(sender_id=sender_id, request_id=request_id).first()


def _host_share_total(stream_id):
    """Diamonds the host earned from the 30% share of gifts sent to guests in this stream."""
    total = (
        db.session.query(func.coalesce(func.sum(Gift.host_diamonds), 0))
        .filter(Gift.stream_id == stream_id)
        .scalar()
    )
    return int(total or 0)


def diamonds_by_recipient(stream):
    """{user id: diamonds that person earned during this stream} (shown on their video tile).
    The host's number includes the share of the gifts sent to guests."""
    rows = (
        db.session.query(Gift.recipient_id, func.coalesce(func.sum(Gift.diamonds_earned), 0))
        .filter(Gift.stream_id == stream.id)
        .group_by(Gift.recipient_id)
        .all()
    )
    totals = {recipient_id: int(total) for recipient_id, total in rows}
    totals[stream.host_id] = totals.get(stream.host_id, 0) + _host_share_total(stream.id)
    return totals


def diamonds_for_recipient(stream, recipient_id):
    total = (
        db.session.query(func.coalesce(func.sum(Gift.diamonds_earned), 0))
        .filter(Gift.stream_id == stream.id, Gift.recipient_id == recipient_id)
        .scalar()
    )
    total = int(total or 0)
    if recipient_id == stream.host_id:
        total += _host_share_total(stream.id)
    return total

"""Database functions for flower gifts."""
from extensions import db
from model.model import Gift


def create_gift(stream_id, sender_id, recipient_id, quantity, diamonds_earned, request_id):
    gift = Gift(
        stream_id=stream_id,
        sender_id=sender_id,
        recipient_id=recipient_id,
        quantity=quantity,
        diamonds_earned=diamonds_earned,
        request_id=request_id,
    )
    db.session.add(gift)
    db.session.flush()
    return gift


def get_gift_by_request(sender_id, request_id):
    return Gift.query.filter_by(sender_id=sender_id, request_id=request_id).first()

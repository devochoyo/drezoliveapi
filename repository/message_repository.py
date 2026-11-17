"""Database functions for private conversations and messages."""
from sqlalchemy import func, or_

from extensions import db
from model.model import Conversation, Message, utcnow


def get_conversation(conversation_id):
    return db.session.get(Conversation, conversation_id)


def get_conversation_between(user_a, user_b):
    one, two = sorted((user_a, user_b))
    return Conversation.query.filter_by(user_one_id=one, user_two_id=two).first()


def create_conversation(user_a, user_b):
    one, two = sorted((user_a, user_b))
    conversation = Conversation(user_one_id=one, user_two_id=two)
    db.session.add(conversation)
    db.session.flush()
    return conversation


def list_conversations(user_id, limit, offset):
    return (
        Conversation.query.filter(or_(Conversation.user_one_id == user_id, Conversation.user_two_id == user_id))
        .order_by(Conversation.last_message_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def create_message(conversation, sender_id, receiver_id, body):
    message = Message(conversation_id=conversation.id, sender_id=sender_id, receiver_id=receiver_id, body=body)
    db.session.add(message)
    conversation.last_message_at = utcnow()
    db.session.flush()
    return message


def get_last_message(conversation_id):
    return Message.query.filter_by(conversation_id=conversation_id).order_by(Message.id.desc()).first()


def unread_count(conversation_id, user_id):
    return Message.query.filter(
        Message.conversation_id == conversation_id,
        Message.receiver_id == user_id,
        Message.status != "read",
    ).count()


def list_messages(conversation_id, limit, before_id=None):
    """Newest first. The service reverses them into chronological order."""
    query = Message.query.filter_by(conversation_id=conversation_id)
    if before_id:
        query = query.filter(Message.id < before_id)
    return query.order_by(Message.id.desc()).limit(limit).all()


def mark_delivered(user_id):
    """Every message waiting for this user becomes 'delivered'."""
    Message.query.filter(Message.receiver_id == user_id, Message.status == "sent").update(
        {"status": "delivered", "delivered_at": utcnow()}, synchronize_session=False
    )
    db.session.flush()


def mark_conversation_read(conversation_id, user_id):
    now = utcnow()
    Message.query.filter(
        Message.conversation_id == conversation_id,
        Message.receiver_id == user_id,
        Message.status.in_(["sent", "delivered"]),
    ).update(
        {"status": "read", "read_at": now, "delivered_at": func.coalesce(Message.delivered_at, now)},
        synchronize_session=False,
    )
    db.session.flush()


def pending_delivery_pairs(user_id):
    """(conversation_id, sender_id) pairs that have messages waiting for this user."""
    rows = (
        db.session.query(Message.conversation_id, Message.sender_id)
        .filter(Message.receiver_id == user_id, Message.status == "sent")
        .distinct()
        .all()
    )
    return [(row[0], row[1]) for row in rows]


def mark_message_delivered(message):
    message.status = "delivered"
    message.delivered_at = utcnow()
    db.session.flush()

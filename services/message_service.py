"""Private messaging between two users."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from model.model import iso
from repository import follow_repository, message_repository, user_repository
from services import notification_service, profile_service, realtime_service
from services.api_service import ApiError

MAX_MESSAGE_LENGTH = 2000
PREVIEW_LENGTH = 100


def _get_or_create_conversation(user_a, user_b):
    conversation = message_repository.get_conversation_between(user_a, user_b)
    if conversation:
        return conversation
    try:
        with db.session.begin_nested():  # savepoint, so a race does not break the whole transaction
            return message_repository.create_conversation(user_a, user_b)
    except IntegrityError:
        return message_repository.get_conversation_between(user_a, user_b)


def _get_conversation_for_user(conversation_id, user_id):
    conversation = message_repository.get_conversation(conversation_id)
    if not conversation or user_id not in (conversation.user_one_id, conversation.user_two_id):
        raise ApiError("Conversation not found.", 404)
    return conversation


def deliver_pending(user_id):
    """Messages waiting for this user become 'delivered'; their senders are told over WebSocket."""
    pairs = message_repository.pending_delivery_pairs(user_id)
    if not pairs:
        return
    message_repository.mark_delivered(user_id)
    for conversation_id, sender_id in pairs:
        realtime_service.queue_event(
            "message:status",
            {"conversation_id": conversation_id, "status": "delivered"},
            realtime_service.user_room(sender_id),
        )
    db.session.commit()


def send_message(sender_id, receiver_id, body):
    if not isinstance(body, str):
        raise ApiError("body must be text.", 400)
    body = body.strip()
    if not body:
        raise ApiError("Message cannot be empty.", 400)
    if len(body) > MAX_MESSAGE_LENGTH:
        raise ApiError(f"Message is too long (max {MAX_MESSAGE_LENGTH} characters).", 400)
    if sender_id == receiver_id:
        raise ApiError("You cannot message yourself.", 400)

    receiver = user_repository.get_user_by_id(receiver_id)
    if not receiver or not receiver.is_active:
        raise ApiError("User not found.", 404)
    if follow_repository.is_blocked_either_way(sender_id, receiver_id):
        raise ApiError("You cannot message this user.", 403, "blocked")

    conversation = _get_or_create_conversation(sender_id, receiver_id)
    had_unread = message_repository.unread_count(conversation.id, receiver_id) > 0
    message = message_repository.create_message(conversation, sender_id, receiver_id, body)
    if realtime_service.is_online(receiver_id):
        message_repository.mark_message_delivered(message)  # receiver is connected right now
    realtime_service.queue_event("message:new", message.to_dict(receiver_id), realtime_service.user_room(receiver_id))

    # One notification per burst of messages, not one per message
    if not had_unread:
        sender = user_repository.get_user_by_id(sender_id)
        notification_service.create_notification(
            receiver_id, "new_message", f"New message from {sender.full_name}", body[:PREVIEW_LENGTH]
        )
    db.session.commit()
    return {"message": message.to_dict(sender_id)}


def list_conversations(user_id, page, per_page):
    # Opening the chat list means waiting messages have reached this phone -> 'delivered'
    deliver_pending(user_id)

    rows = []
    for conversation in message_repository.list_conversations(user_id, per_page, (page - 1) * per_page):
        other = user_repository.get_user_by_id(conversation.other_user_id(user_id))
        last = message_repository.get_last_message(conversation.id)
        rows.append(
            {
                "conversation_id": conversation.id,
                "user": profile_service.user_brief(other),
                "last_message": {
                    "id": last.id,
                    "body": last.body[:PREVIEW_LENGTH],
                    "sender_id": last.sender_id,
                    "status": last.status,
                    "created_at": iso(last.created_at),
                },
                "unread_count": message_repository.unread_count(conversation.id, user_id),
                "last_message_at": iso(conversation.last_message_at),
            }
        )
    return {"conversations": rows, "page": page, "per_page": per_page}


def get_messages(user_id, conversation_id, limit, before_id):
    """Returns up to `limit` messages in chronological order. Use next_before_id to load older ones."""
    conversation = _get_conversation_for_user(conversation_id, user_id)
    deliver_pending(user_id)

    messages = message_repository.list_messages(conversation.id, limit + 1, before_id)
    has_more = len(messages) > limit
    messages = messages[:limit]
    messages.reverse()  # oldest first, the way a chat screen shows them
    other = user_repository.get_user_by_id(conversation.other_user_id(user_id))
    return {
        "conversation_id": conversation.id,
        "user": profile_service.user_brief(other),
        "messages": [message.to_dict(user_id) for message in messages],
        "has_more": has_more,
        "next_before_id": messages[0].id if has_more and messages else None,
    }


def mark_conversation_read(user_id, conversation_id):
    conversation = _get_conversation_for_user(conversation_id, user_id)
    message_repository.mark_conversation_read(conversation.id, user_id)
    db.session.commit()
    # Tell the other person their messages were read (blue ticks)
    realtime_service.queue_event(
        "message:status",
        {"conversation_id": conversation.id, "status": "read"},
        realtime_service.user_room(conversation.other_user_id(user_id)),
    )
    return {"unread_count": 0}

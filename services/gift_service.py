"""Sending flowers to a person on stage during a live stream."""
from extensions import db
from model.model import iso
from repository import follow_repository, gift_repository, live_stream_repository, participant_repository
from services import diamond_service, flower_service, live_stream_service, profile_service, realtime_service, wallet_service
from services.api_service import ApiError

MAX_FLOWERS_PER_GIFT = 1000


def _result(gift, sender_wallet, duplicate=False):
    return {"gift": gift.to_dict(), "duplicate": duplicate, "flowers_left": sender_wallet.flowers}


def send_flowers(sender_id, stream_id, recipient_id, quantity, request_id=None):
    """Sender loses flowers, recipient earns diamonds (default 2 flowers = 1 diamond).

    request_id: any unique string (e.g. a UUID) made by the app for this tap.
    If the same request_id arrives twice (network retry), the flowers are charged once.
    """
    if quantity > MAX_FLOWERS_PER_GIFT:
        raise ApiError(f"You can send at most {MAX_FLOWERS_PER_GIFT} flowers at once.", 400)
    if request_id is not None and (not isinstance(request_id, str) or not 1 <= len(request_id) <= 64):
        raise ApiError("request_id must be a string of 1-64 characters.", 400)
    if sender_id == recipient_id:
        raise ApiError("You cannot send flowers to yourself.", 400)

    stream = live_stream_repository.get_stream(stream_id)
    if not stream:
        raise ApiError("Live stream not found.", 404)
    if stream.status != "live":
        raise ApiError("This live stream is not live.", 409, "stream_not_live")

    # A sender whose connection only dropped for a moment is put back instead of being refused
    sender = live_stream_service.require_active_member(stream, sender_id, "Join the live stream before sending flowers.")

    # Flowers can only go to someone on stage: the host or an active guest
    recipient = participant_repository.get_participant(stream_id, recipient_id)
    if not recipient or recipient.status != "active" or recipient.role not in ("host", "guest"):
        raise ApiError("This person is not on stage in this live stream.", 400, "invalid_recipient")
    if follow_repository.is_blocked_either_way(sender_id, recipient_id):
        raise ApiError("You cannot send flowers to this user.", 403, "blocked")

    # Lock both wallets, then re-check for a duplicate (a parallel retry may have just finished)
    wallets = wallet_service.lock_wallets([sender_id, recipient_id])
    sender_wallet, recipient_wallet = wallets[sender_id], wallets[recipient_id]
    if request_id:
        existing = gift_repository.get_gift_by_request(sender_id, request_id)
        if existing:
            return _result(existing, sender_wallet, duplicate=True)

    reference = wallet_service.new_reference("gift")
    flower_service.spend_flowers(sender_wallet, quantity, "flower_sent", reference, f"Sent {quantity} flowers")
    diamonds = diamond_service.earn_diamonds_from_flowers(recipient_wallet, quantity, reference)
    gift = gift_repository.create_gift(stream_id, sender_id, recipient_id, quantity, diamonds, request_id)
    # The recipient's total for this live (shown on their video tile, like the coins on TikTok)
    recipient_diamonds = gift_repository.diamonds_for_recipient(stream_id, recipient_id)
    # Everyone in the live room sees the flower animation (sent after the request succeeds)
    realtime_service.queue_event(
        "flower:new",
        {
            "gift_id": gift.id,
            "stream_id": stream_id,
            "quantity": quantity,
            "sender": profile_service.user_brief(sender.user),
            "recipient": profile_service.user_brief(recipient.user),
            "recipient_diamonds": recipient_diamonds,
            "created_at": iso(gift.created_at),
        },
        realtime_service.stream_room(stream_id),
    )
    db.session.commit()
    return _result(gift, sender_wallet)

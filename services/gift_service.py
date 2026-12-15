"""Sending flowers to a person on stage during a live stream."""
from extensions import db
from model.model import iso
from repository import (
    follow_repository,
    gift_item_repository,
    gift_repository,
    live_stream_repository,
    participant_repository,
)
from services import diamond_service, flower_service, live_stream_service, profile_service, realtime_service, wallet_service
from services.api_service import ApiError

MAX_FLOWERS_PER_GIFT = 1000  # most flowers (quantity x item price) one tap may cost
DEFAULT_ITEM = "flower"
HOST_SHARE_PERCENT = 30  # of every gift a GUEST receives; the guest keeps the other 70%


def list_items():
    """The gifts shown in the app's gift sheet (only active ones, in the admin's order)."""
    gift_item_repository.ensure_defaults()
    return {"items": [item.to_dict() for item in gift_item_repository.list_items(only_active=True)]}


def _result(gift, sender_wallet, duplicate=False):
    return {"gift": gift.to_dict(), "duplicate": duplicate, "flowers_left": sender_wallet.flowers}


def send_flowers(sender_id, stream_id, recipient_id, quantity, request_id=None, item_code=None):
    """Sender loses flowers, recipient earns diamonds (default 2 flowers = 1 diamond).

    item_code: which gift ("flower", "golden_crown", ...). Without it the original flower is sent.
    One item costs the item's flower_cost flowers (the admin sets it), so 3 crowns at a price of 5
    cost 15 flowers.

    request_id: any unique string (e.g. a UUID) made by the app for this tap.
    If the same request_id arrives twice (network retry), the flowers are charged once.
    """
    code = item_code or DEFAULT_ITEM
    if not isinstance(code, str):
        raise ApiError("item must be a text code such as \"flower\".", 400)
    gift_item_repository.ensure_defaults()
    item = gift_item_repository.get_by_code(code)
    if not item or not item.is_active:
        raise ApiError("This gift is not available.", 404, "item_unavailable")
    unit_cost = item.flower_cost
    total_cost = quantity * unit_cost
    if total_cost > MAX_FLOWERS_PER_GIFT:
        raise ApiError(f"You can send at most {MAX_FLOWERS_PER_GIFT} flowers' worth at once.", 400)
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

    # Lock the wallets, then re-check for a duplicate (a parallel retry may have just finished)
    shares_with_host = recipient.role == "guest" and recipient_id != stream.host_id
    wallet_ids = [sender_id, recipient_id] + ([stream.host_id] if shares_with_host else [])
    wallets = wallet_service.lock_wallets(wallet_ids)
    sender_wallet, recipient_wallet = wallets[sender_id], wallets[recipient_id]
    if request_id:
        existing = gift_repository.get_gift_by_request(sender_id, request_id)
        if existing:
            return _result(existing, sender_wallet, duplicate=True)

    reference = wallet_service.new_reference("gift")
    what = f"{quantity} flowers" if code == DEFAULT_ITEM and unit_cost == 1 else f"{quantity} x {item.name}"
    flower_service.spend_flowers(sender_wallet, total_cost, "flower_sent", reference, f"Sent {what}")
    host_flowers, host_diamonds = 0, 0
    if shares_with_host:
        host_wallet = wallets[stream.host_id]
        # Parts of a flower are carried over, so small gifts add up to exactly 30%
        hundredths = host_wallet.host_share_remainder + total_cost * HOST_SHARE_PERCENT
        host_flowers = hundredths // 100
        host_wallet.host_share_remainder = hundredths % 100
        if host_flowers:
            host_diamonds = diamond_service.earn_diamonds_from_flowers(host_wallet, host_flowers, reference)
    diamonds = 0
    if total_cost > host_flowers:
        diamonds = diamond_service.earn_diamonds_from_flowers(recipient_wallet, total_cost - host_flowers, reference)
    gift = gift_repository.create_gift(
        stream_id, sender_id, recipient_id, quantity, diamonds, request_id, item_code=code, unit_cost=unit_cost,
        host_flowers=host_flowers, host_diamonds=host_diamonds,
    )
    # Totals for this live (shown on the video tiles, like the coins on TikTok)
    recipient_diamonds = gift_repository.diamonds_for_recipient(stream, recipient_id)
    host_total = gift_repository.diamonds_for_recipient(stream, stream.host_id)
    # Everyone in the live room sees the flower animation (sent after the request succeeds)
    realtime_service.queue_event(
        "flower:new",
        {
            "gift_id": gift.id,
            "stream_id": stream_id,
            "quantity": quantity,
            "item": {"code": code, "name": item.name},
            "flowers_spent": total_cost,
            "request_id": request_id,  # lets the sender's own app skip the echo of what it already showed
            "sender": profile_service.user_brief(sender.user),
            "recipient": profile_service.user_brief(recipient.user),
            "recipient_diamonds": recipient_diamonds,
            "host_id": stream.host_id,
            "host_diamonds": host_total,
            "created_at": iso(gift.created_at),
        },
        realtime_service.stream_room(stream_id),
    )
    db.session.commit()
    return _result(gift, sender_wallet)

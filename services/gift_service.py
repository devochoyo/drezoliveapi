"""Buying gifts and sending them to a person on stage during a live stream."""
from extensions import db
from model.model import iso
from repository import (
    follow_repository,
    gift_item_repository,
    gift_repository,
    gift_stock_repository,
    live_stream_repository,
    participant_repository,
)
from services import (
    coin_service,
    diamond_service,
    flower_service,
    live_stream_service,
    profile_service,
    realtime_service,
    wallet_service,
)
from services.api_service import ApiError

MAX_GIFTS_PER_TAP = 1000  # most items one send may contain
MAX_GIFTS_PER_PURCHASE = 10000
DEFAULT_ITEM = "flower"
HOST_SHARE_PERCENT = 30  # of every gift a GUEST receives; the guest keeps the other 70%


def _stock(wallet, code):
    """How many of this gift the wallet's owner has. Flowers live in the wallet, the rest in gift_stock."""
    if code == DEFAULT_ITEM:
        return wallet.flowers
    return gift_stock_repository.get_quantity(wallet.user_id, code)


def _add_stock(wallet, code, amount, tx_type, reference, description):
    if code == DEFAULT_ITEM:
        flower_service.add_flowers(wallet, amount, tx_type, reference, description)
    else:
        gift_stock_repository.change_quantity(wallet.user_id, code, amount)


def _take_stock(wallet, code, amount, tx_type, reference, description):
    if code == DEFAULT_ITEM:
        flower_service.spend_flowers(wallet, amount, tx_type, reference, description)
    else:
        gift_stock_repository.change_quantity(wallet.user_id, code, -amount)


def _active_item(code):
    if not isinstance(code, str):
        raise ApiError("item must be a text code such as \"flower\".", 400)
    gift_item_repository.ensure_defaults()
    item = gift_item_repository.get_by_code(code)
    if not item or not item.is_active:
        raise ApiError("This gift is not available.", 404, "item_unavailable")
    return item


def list_items(user_id):
    """The gifts shown in the gift sheet and the Buy Gifts screen: price in coins and how many the person owns."""
    gift_item_repository.ensure_defaults()
    summary = wallet_service.get_wallet_summary(user_id)
    owned = summary["gifts"]
    items = []
    for item in gift_item_repository.list_items(only_active=True):
        items.append(dict(item.to_dict(), owned=owned.get(item.code, 0)))
    return {"items": items, "wallet": {k: v for k, v in summary.items() if k != "gifts"},
            "diamond_to_coins": wallet_service.get_setting_int("diamond_to_coins")}


def buy_gifts(user_id, code, quantity, pay_with):
    """Adds gifts to the person's stock. pay_with: 'coins' (the gift's price) or 'diamonds'
    (the same value in diamonds at the admin's diamond-to-coins rate, rounded up)."""
    if quantity > MAX_GIFTS_PER_PURCHASE:
        raise ApiError(f"You can buy at most {MAX_GIFTS_PER_PURCHASE} gifts at once.", 400)
    if pay_with not in ("coins", "diamonds"):
        raise ApiError("pay_with must be 'coins' or 'diamonds'.", 400)
    item = _active_item(code)

    wallet = wallet_service.lock_wallets([user_id])[user_id]
    reference = wallet_service.new_reference("gift_purchase")
    coins_value = quantity * item.coin_cost
    what = f"{quantity} x {item.name}"
    if pay_with == "coins":
        cost = coins_value
        coin_service.spend_coins(wallet, cost, "gift_purchase", reference, f"Bought {what}")
    else:
        rate = wallet_service.get_setting_int("diamond_to_coins")
        cost = -(-coins_value // rate)
        diamond_service.spend_diamonds(wallet, cost, "gift_purchase", reference, f"Bought {what}")
    _add_stock(wallet, item.code, quantity, "gift_purchase", reference, f"Bought {what}")
    db.session.commit()
    return {"item": item.code, "bought": quantity, "cost": cost, "paid_with": pay_with,
            "wallet": wallet_service.get_wallet_summary(user_id)}


def _result(gift, sender_id, duplicate=False):
    return {"gift": gift.to_dict(), "duplicate": duplicate, "wallet": wallet_service.get_wallet_summary(sender_id)}


def send_flowers(sender_id, stream_id, recipient_id, quantity, request_id=None, item_code=None):
    """Sends gifts to a person on stage. The recipient earns diamonds from the coin value of the gift.

    item_code: which gift ("flower", "golden_crown", ...). Without it the original flower is sent.
    The sender's stock of that gift is used first; any missing items are paid in coins at the
    admin's price (coin_cost). The recipient earns the same either way.

    request_id: any unique string (e.g. a UUID) made by the app for this tap.
    If the same request_id arrives twice (network retry), the sender is charged once.
    """
    code = item_code or DEFAULT_ITEM
    item = _active_item(code)
    unit_coins = item.coin_cost
    total_value = quantity * unit_coins  # in coins, whatever the sender paid with
    if quantity > MAX_GIFTS_PER_TAP:
        raise ApiError(f"You can send at most {MAX_GIFTS_PER_TAP} gifts at once.", 400)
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
            return _result(existing, sender_id, duplicate=True)

    reference = wallet_service.new_reference("gift")
    what = f"{quantity} x {item.name}"
    from_stock = min(quantity, _stock(sender_wallet, code))
    if from_stock:
        _take_stock(sender_wallet, code, from_stock, "gift_sent", reference, f"Sent {from_stock} x {item.name}")
    to_pay = quantity - from_stock
    if to_pay:
        coin_service.spend_coins(sender_wallet, to_pay * unit_coins, "gift_sent", reference, f"Sent {to_pay} x {item.name}")
    host_coins, host_diamonds = 0, 0
    if shares_with_host:
        host_wallet = wallets[stream.host_id]
        # Parts of a coin are carried over, so small gifts add up to exactly 30%
        hundredths = host_wallet.host_share_remainder + total_value * HOST_SHARE_PERCENT
        host_coins = hundredths // 100
        host_wallet.host_share_remainder = hundredths % 100
        if host_coins:
            host_diamonds = diamond_service.earn_diamonds_from_coins(host_wallet, host_coins, reference)
    diamonds = 0
    if total_value > host_coins:
        diamonds = diamond_service.earn_diamonds_from_coins(recipient_wallet, total_value - host_coins, reference)
    gift = gift_repository.create_gift(
        stream_id, sender_id, recipient_id, quantity, diamonds, request_id, item_code=code, unit_coins=unit_coins,
        host_coins=host_coins, host_diamonds=host_diamonds,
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
            "coins_value": total_value,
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
    return _result(gift, sender_id)


def get_my_earnings(stream_id, user_id):
    """Diamonds this person earned from gifts during one live stream (shown after the live ends)."""
    stream = live_stream_repository.get_stream(stream_id)
    if not stream:
        raise ApiError("Live stream not found.", 404)
    return {"stream_id": stream.id, "diamonds_earned": gift_repository.diamonds_for_recipient(stream, user_id)}

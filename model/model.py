"""All database models.

Relationship overview
---------------------
User 1--1 Profile, User 1--1 Wallet
User 1--* Follow (follower / following), User 1--* BlockedUser (blocker / blocked)
User 1--* LiveStream (as host)
LiveStream 1--* LiveParticipant (host, guests, viewers), 1--* JoinRequest and 1--* LiveInvite
Conversation 1--* Message (a conversation always belongs to exactly two users)
User 1--* Notification, User 1--* Transaction (wallet history)
User 1--* Purchase (Google Play coin purchases)
User 1--* User (referrals: referred_by -> the people this user invited), User 1--* ReferralReward
LiveStream 1--* Gift (flowers sent: sender -> recipient)
User 1--* PaymentMethod, User 1--* Withdrawal
User 1--* Post, Post 1--* PostImage, Post 1--* PostLike, Post 1--* PostComment (Home feed posts)
"""
from datetime import datetime, timezone

from extensions import db


def utcnow():
    """Current UTC time (without tzinfo) - what our DateTime columns store."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value):
    """Turn a datetime into an ISO string for JSON responses."""
    return value.isoformat() + "Z" if value else None


# ---------------------------------------------------------------------------
# Users, profiles, authentication
# ---------------------------------------------------------------------------
class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    username = db.Column(db.String(50), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)  # False = suspended by an admin
    suspension_reason = db.Column(db.String(255))  # shown on the app's "account suspended" page
    referral_code = db.Column(db.String(12), nullable=False)  # the code this user shares with friends
    referred_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (db.UniqueConstraint("referral_code", name="uq_users_referral_code"),)

    profile = db.relationship("Profile", backref="user", uselist=False, cascade="all, delete-orphan")
    wallet = db.relationship("Wallet", backref="user", uselist=False, cascade="all, delete-orphan")
    referred_by = db.relationship("User", remote_side=[id], backref="referred_users")


class Profile(db.Model):
    __tablename__ = "profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    bio = db.Column(db.String(300))
    avatar_url = db.Column(db.String(500))
    country = db.Column(db.String(2))  # ISO country code, e.g. "NG"
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class PasswordResetToken(db.Model):
    __tablename__ = "password_reset_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)  # we never store the raw token
    expires_at = db.Column(db.DateTime, nullable=False)
    used_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


# ---------------------------------------------------------------------------
# Social graph
# ---------------------------------------------------------------------------
class Follow(db.Model):
    __tablename__ = "follows"

    id = db.Column(db.Integer, primary_key=True)
    follower_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    following_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("follower_id", "following_id", name="uq_follow_pair"),
        db.CheckConstraint("follower_id <> following_id", name="ck_follow_not_self"),
    )

    follower = db.relationship("User", foreign_keys=[follower_id], backref="following_links")
    following = db.relationship("User", foreign_keys=[following_id], backref="follower_links")


class BlockedUser(db.Model):
    __tablename__ = "blocked_users"

    id = db.Column(db.Integer, primary_key=True)
    blocker_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    blocked_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("blocker_id", "blocked_id", name="uq_block_pair"),
        db.CheckConstraint("blocker_id <> blocked_id", name="ck_block_not_self"),
    )

    blocker = db.relationship("User", foreign_keys=[blocker_id], backref="blocks_made")
    blocked = db.relationship("User", foreign_keys=[blocked_id], backref="blocks_received")


# ---------------------------------------------------------------------------
# Live streaming
# ---------------------------------------------------------------------------
class LiveStream(db.Model):
    __tablename__ = "live_streams"

    id = db.Column(db.Integer, primary_key=True)
    host_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False, default="Live stream")
    room_id = db.Column(db.String(64), unique=True, nullable=False)  # VideoSDK room id
    status = db.Column(db.String(20), nullable=False, default="created")  # created | live | ended
    like_count = db.Column(db.Integer, nullable=False, default=0)
    max_participants = db.Column(db.Integer, nullable=False, default=9)  # host + guests on stage
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    started_at = db.Column(db.DateTime)
    ended_at = db.Column(db.DateTime)
    # Last time the host's app proved it is still there (heartbeat, polling, socket). Stored in the
    # database so the "host is gone" check does not depend on in-memory socket state alone.
    host_last_seen = db.Column(db.DateTime)
    # The text box the host shows on top of the video. x / y are its position as a share (0..1)
    # of the free space in the video area, so it lands in the same place on every phone size.
    overlay_text = db.Column(db.String(100))
    overlay_x = db.Column(db.Float, nullable=False, default=0.5, server_default="0.5")
    overlay_y = db.Column(db.Float, nullable=False, default=0.6, server_default="0.6")
    # The guest the host moved into the big picture (empty = the host is in it)
    featured_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (
        db.Index("ix_live_streams_status_started", "status", "started_at"),
        # A host can only have ONE unfinished stream at a time
        db.Index(
            "uq_one_active_stream_per_host",
            "host_id",
            unique=True,
            postgresql_where=db.text("status IN ('created', 'live')"),
        ),
    )

    host = db.relationship("User", foreign_keys=[host_id], backref="live_streams")


class LiveParticipant(db.Model):
    """Everyone who joined a stream: the host, guests (on stage) and viewers."""

    __tablename__ = "live_participants"

    id = db.Column(db.Integer, primary_key=True)
    stream_id = db.Column(db.Integer, db.ForeignKey("live_streams.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = db.Column(db.String(10), nullable=False, default="viewer")  # host | guest | viewer
    status = db.Column(db.String(10), nullable=False, default="active")  # active | left | removed | dropped (connection lost)
    joined_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    left_at = db.Column(db.DateTime)

    __table_args__ = (
        db.UniqueConstraint("stream_id", "user_id", name="uq_stream_participant"),
        db.Index("ix_participants_stream_status", "stream_id", "status"),
    )

    stream = db.relationship("LiveStream", backref=db.backref("participants", lazy="dynamic"))
    user = db.relationship("User")


class JoinRequest(db.Model):
    """A viewer asking the host to let them join the stream as a guest."""

    __tablename__ = "join_requests"

    id = db.Column(db.Integer, primary_key=True)
    stream_id = db.Column(db.Integer, db.ForeignKey("live_streams.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending")  # pending|approved|rejected|cancelled
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime)

    __table_args__ = (
        db.Index("ix_join_requests_stream_status", "stream_id", "status"),
        # One pending request per user per stream
        db.Index(
            "uq_join_request_pending",
            "stream_id",
            "user_id",
            unique=True,
            postgresql_where=db.text("status = 'pending'"),
        ),
    )

    stream = db.relationship("LiveStream", backref=db.backref("join_requests", lazy="dynamic"))
    user = db.relationship("User")


class LiveInvite(db.Model):
    """The host asking a viewer to join the stage as a guest (the opposite of a JoinRequest)."""

    __tablename__ = "live_invites"

    id = db.Column(db.Integer, primary_key=True)
    stream_id = db.Column(db.Integer, db.ForeignKey("live_streams.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)  # the invited viewer
    status = db.Column(db.String(10), nullable=False, default="pending")  # pending|accepted|rejected|cancelled
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime)

    __table_args__ = (
        db.Index("ix_live_invites_stream_status", "stream_id", "status"),
        # One pending invitation per viewer per stream
        db.Index(
            "uq_live_invite_pending",
            "stream_id",
            "user_id",
            unique=True,
            postgresql_where=db.text("status = 'pending'"),
        ),
    )

    stream = db.relationship("LiveStream", backref=db.backref("invites", lazy="dynamic"))
    user = db.relationship("User")


# ---------------------------------------------------------------------------
# Messaging and notifications
# ---------------------------------------------------------------------------
class Conversation(db.Model):
    """A private chat between two users. user_one_id is always the smaller id."""

    __tablename__ = "conversations"

    id = db.Column(db.Integer, primary_key=True)
    user_one_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    user_two_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    last_message_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("user_one_id", "user_two_id", name="uq_conversation_pair"),
        db.CheckConstraint("user_one_id < user_two_id", name="ck_conversation_order"),
    )

    user_one = db.relationship("User", foreign_keys=[user_one_id])
    user_two = db.relationship("User", foreign_keys=[user_two_id])

    def other_user_id(self, user_id):
        return self.user_two_id if self.user_one_id == user_id else self.user_one_id


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="sent")  # sent | delivered | read
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    delivered_at = db.Column(db.DateTime)
    read_at = db.Column(db.DateTime)

    __table_args__ = (
        db.Index("ix_messages_conversation_id_id", "conversation_id", "id"),
        db.Index("ix_messages_receiver_status", "receiver_id", "status"),
    )

    conversation = db.relationship("Conversation", backref=db.backref("messages", lazy="dynamic"))
    sender = db.relationship("User", foreign_keys=[sender_id])
    receiver = db.relationship("User", foreign_keys=[receiver_id])

    def to_dict(self, current_user_id=None):
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "sender_id": self.sender_id,
            "receiver_id": self.receiver_id,
            "body": self.body,
            "status": self.status,
            "is_mine": self.sender_id == current_user_id,
            "created_at": iso(self.created_at),
            "delivered_at": iso(self.delivered_at),
            "read_at": iso(self.read_at),
        }


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    notif_type = db.Column(db.String(40), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    body = db.Column(db.String(300))
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (db.Index("ix_notifications_user_read", "user_id", "is_read"),)

    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "type": self.notif_type,
            "title": self.title,
            "body": self.body,
            "is_read": self.is_read,
            "created_at": iso(self.created_at),
        }


# ---------------------------------------------------------------------------
# Wallet, coins, flowers, diamonds
# ---------------------------------------------------------------------------
class Wallet(db.Model):
    """One row per user holding the three virtual balances."""

    __tablename__ = "wallets"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    coins = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")
    flowers = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")
    diamonds = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")
    # Flowers received that do not yet make a whole diamond (e.g. 1 of the 2 needed)
    diamond_remainder = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    # Host share of guests' gifts that does not yet make a whole flower, in hundredths of a flower
    host_share_remainder = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    # The database itself refuses negative balances - a last safety net
    __table_args__ = (
        db.CheckConstraint("coins >= 0", name="ck_wallet_coins_non_negative"),
        db.CheckConstraint("flowers >= 0", name="ck_wallet_flowers_non_negative"),
        db.CheckConstraint("diamonds >= 0", name="ck_wallet_diamonds_non_negative"),
    )


class Transaction(db.Model):
    """Wallet history. Every balance change creates one row. amount is signed (+/-)."""

    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    tx_type = db.Column(db.String(40), nullable=False)
    asset = db.Column(db.String(10), nullable=False)  # coins | flowers | diamonds
    amount = db.Column(db.BigInteger, nullable=False)
    balance_after = db.Column(db.BigInteger, nullable=False)
    reference = db.Column(db.String(100))  # groups rows that belong to the same operation
    description = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (db.Index("ix_transactions_user_created", "user_id", "created_at"),)

    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "type": self.tx_type,
            "asset": self.asset,
            "amount": self.amount,
            "balance_after": self.balance_after,
            "reference": self.reference,
            "description": self.description,
            "created_at": iso(self.created_at),
        }


class AppSetting(db.Model):
    """Admin-changeable values (conversion rates etc.). Defaults live in wallet_repository."""

    __tablename__ = "app_settings"

    name = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class CoinPackage(db.Model):
    """Coin packages sold through Google Play. product_id must match the Play Console product."""

    __tablename__ = "coin_packages"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.String(100), unique=True, nullable=False)
    coins = db.Column(db.Integer, nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    def to_dict(self):
        return {"product_id": self.product_id, "coins": self.coins}


class Purchase(db.Model):
    """A verified Google Play coin purchase."""

    __tablename__ = "purchases"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id = db.Column(db.String(100), nullable=False)
    purchase_token = db.Column(db.String(1024), unique=True, nullable=False)  # blocks double-crediting
    order_id = db.Column(db.String(100))
    coins = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="completed")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "product_id": self.product_id,
            "coins": self.coins,
            "order_id": self.order_id,
            "status": self.status,
            "created_at": iso(self.created_at),
        }


# The gifts people can send during a live stream. "flower" is the original one; the others are
# drawings in the app (the code matches the picture). Admins change the price, name and order.
DEFAULT_GIFT_ITEMS = [
    # (code, name, coin_cost, sort_order)
    ("flower", "Flower", 2, 0),
    ("golden_crown", "Golden Crown", 10, 1),
    ("love_rocket", "Love Rocket", 20, 2),
    ("diamond_ring", "Diamond Ring", 40, 3),
]


class GiftItem(db.Model):
    """One kind of gift. The admin sets its price in coins (coin_cost). A gift is paid from the sender's
    stock of that gift first (see GiftStock; flowers live in wallets.flowers) and the rest in coins.
    The receiver earns diamonds from the coin value of the gift. flower_cost is the old price and is
    no longer used."""

    __tablename__ = "gift_items"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(40), nullable=False)
    flower_cost = db.Column(db.Integer, nullable=False, default=1)
    coin_cost = db.Column(db.Integer, nullable=False, default=2, server_default="2")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    sort_order = db.Column(db.Integer, nullable=False, default=0)

    __table_args__ = (
        db.CheckConstraint("flower_cost >= 1", name="ck_gift_item_cost_positive"),
        db.CheckConstraint("coin_cost >= 1", name="ck_gift_item_coin_cost_positive"),
    )

    def to_dict(self):
        return {"id": self.id, "code": self.code, "name": self.name, "coin_cost": self.coin_cost}


class GiftStock(db.Model):
    """Gifts a user bought and still owns (everything except flowers, which are in wallets.flowers)."""

    __tablename__ = "gift_stock"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    item_code = db.Column(db.String(30), nullable=False)
    quantity = db.Column(db.BigInteger, nullable=False, default=0, server_default="0")

    __table_args__ = (
        db.UniqueConstraint("user_id", "item_code", name="uq_gift_stock_user_item"),
        db.CheckConstraint("quantity >= 0", name="ck_gift_stock_non_negative"),
    )


class Gift(db.Model):
    """Gifts (flowers and the other items) sent from one user to another during a live stream."""

    __tablename__ = "gifts"

    id = db.Column(db.Integer, primary_key=True)
    stream_id = db.Column(db.Integer, db.ForeignKey("live_streams.id", ondelete="CASCADE"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    recipient_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    quantity = db.Column(db.Integer, nullable=False)  # how many items
    item_code = db.Column(db.String(30), nullable=False, default="flower", server_default="flower")
    unit_cost = db.Column(db.Integer, nullable=False, default=1, server_default="1")  # flowers per item when sent
    diamonds_earned = db.Column(db.Integer, nullable=False, default=0)  # earned by the recipient
    # The host's share of a gift sent to a GUEST (both 0 for gifts sent to the host)
    host_flowers = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    host_diamonds = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    # Price of one item in coins when it was sent, and the host's 30% share in coins
    unit_coins = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    host_coins = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    request_id = db.Column(db.String(64))  # client-made id that prevents double processing
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("sender_id", "request_id", name="uq_gift_sender_request"),
        db.CheckConstraint("quantity > 0", name="ck_gift_quantity_positive"),
    )

    stream = db.relationship("LiveStream")
    sender = db.relationship("User", foreign_keys=[sender_id])
    recipient = db.relationship("User", foreign_keys=[recipient_id])

    def to_dict(self):
        return {
            "id": self.id,
            "stream_id": self.stream_id,
            "sender_id": self.sender_id,
            "recipient_id": self.recipient_id,
            "quantity": self.quantity,
            "item": self.item_code,
            "coins_value": self.quantity * self.unit_coins,
            "diamonds_earned": self.diamonds_earned,
            "created_at": iso(self.created_at),
        }


class ReferralReward(db.Model):
    """Coins paid by the platform to a referrer when the person they invited makes a first purchase.

    referred_id is unique, so a referred person can only ever earn their referrer ONE reward.
    """

    __tablename__ = "referral_rewards"

    id = db.Column(db.Integer, primary_key=True)
    referrer_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    referred_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    purchase_id = db.Column(db.Integer, db.ForeignKey("purchases.id", ondelete="CASCADE"), nullable=False)
    coins = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    referrer = db.relationship("User", foreign_keys=[referrer_id])
    referred = db.relationship("User", foreign_keys=[referred_id])
    purchase = db.relationship("Purchase")


# ---------------------------------------------------------------------------
# Payouts
# ---------------------------------------------------------------------------
class PaymentMethod(db.Model):
    __tablename__ = "payment_methods"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    country = db.Column(db.String(2), nullable=False)
    currency = db.Column(db.String(3), nullable=False)
    account_name = db.Column(db.String(120), nullable=False)
    bank_name = db.Column(db.String(120), nullable=False)
    account_number = db.Column(db.String(40), nullable=False)
    swift_code = db.Column(db.String(11))
    routing_number = db.Column(db.String(20))
    extra_details = db.Column(db.JSON)  # anything else a country needs (IBAN, sort code...)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    user = db.relationship("User")

    def to_dict(self):
        number = self.account_number or ""
        return {
            "id": self.id,
            "country": self.country,
            "currency": self.currency,
            "account_name": self.account_name,
            "bank_name": self.bank_name,
            "account_number_masked": "*" * max(len(number) - 4, 0) + number[-4:],
            "swift_code": self.swift_code,
            "routing_number": self.routing_number,
            "extra_details": self.extra_details,
            "is_default": self.is_default,
            "created_at": iso(self.created_at),
        }


class Withdrawal(db.Model):
    __tablename__ = "withdrawals"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    payment_method_id = db.Column(db.Integer, db.ForeignKey("payment_methods.id"), nullable=False)
    diamonds = db.Column(db.Integer, nullable=False)
    usd_per_diamond = db.Column(db.Numeric(10, 4), nullable=False)  # rate at the time of the request
    usd_amount = db.Column(db.Numeric(12, 2), nullable=False)
    local_currency = db.Column(db.String(3))
    local_amount = db.Column(db.Numeric(14, 2))
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    admin_note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (db.CheckConstraint("diamonds > 0", name="ck_withdrawal_diamonds_positive"),)

    user = db.relationship("User")
    payment_method = db.relationship("PaymentMethod")

    def to_dict(self):
        return {
            "id": self.id,
            "diamonds": self.diamonds,
            "usd_per_diamond": str(self.usd_per_diamond),
            "usd_amount": str(self.usd_amount),
            "local_currency": self.local_currency,
            "local_amount": str(self.local_amount) if self.local_amount is not None else None,
            "status": self.status,  # pending | approved | processing | completed | rejected
            "payment_method_id": self.payment_method_id,
            "admin_note": self.admin_note,
            "created_at": iso(self.created_at),
            "updated_at": iso(self.updated_at),
        }


# ---------------------------------------------------------------------------
# Home feed posts (text and/or pictures, with likes and comments)
# ---------------------------------------------------------------------------
class Post(db.Model):
    __tablename__ = "posts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    caption = db.Column(db.Text)  # may be empty when the post has pictures
    like_count = db.Column(db.Integer, nullable=False, default=0)  # kept in step with post_likes
    comment_count = db.Column(db.Integer, nullable=False, default=0)  # kept in step with post_comments
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", backref="posts")
    images = db.relationship(
        "PostImage", backref="post", order_by="PostImage.position", cascade="all, delete-orphan"
    )


class PostImage(db.Model):
    __tablename__ = "post_images"

    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id", ondelete="CASCADE"), nullable=False, index=True)
    filename = db.Column(db.String(120), nullable=False)  # file inside UPLOAD_FOLDER/posts
    position = db.Column(db.Integer, nullable=False, default=0)  # order inside the post


class PostLike(db.Model):
    __tablename__ = "post_likes"

    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    # One like per person per post
    __table_args__ = (db.UniqueConstraint("post_id", "user_id", name="uq_post_likes_post_user"),)


class PostComment(db.Model):
    __tablename__ = "post_comments"

    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    text = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User")


# ---------------------------------------------------------------------------
# Reports about live streams (reviewed on the admin dashboard)
# ---------------------------------------------------------------------------
class LiveReport(db.Model):
    __tablename__ = "live_reports"

    id = db.Column(db.Integer, primary_key=True)
    stream_id = db.Column(db.Integer, db.ForeignKey("live_streams.id", ondelete="CASCADE"), nullable=False, index=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    host_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # Set when the host reports a viewer or guest; empty when the live itself (the host) is reported
    reported_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"))
    reason = db.Column(db.String(30), nullable=False)
    details = db.Column(db.String(500), nullable=False)
    status = db.Column(db.String(12), nullable=False, default="new")  # new | suspended | dismissed
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    resolved_at = db.Column(db.DateTime)

    __table_args__ = (db.Index("ix_live_reports_status_created", "status", "created_at"),)

    stream = db.relationship("LiveStream")
    reporter = db.relationship("User", foreign_keys=[reporter_id])
    host = db.relationship("User", foreign_keys=[host_id])
    reported_user = db.relationship("User", foreign_keys=[reported_user_id])

"""Admin dashboard logic: admin login, platform statistics, users, coin purchases,
manual withdrawals, live-stream moderation and price / setting changes.

There is ONE admin account. Its email and password live in the server environment
(ADMIN_EMAIL and ADMIN_PASSWORD); nothing about the admin is stored in the database.
The browser keeps a signed, HttpOnly session cookie that is limited to the /admin path.
"""
import hashlib
import hmac
import os
import re
import threading
import time
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from flask import current_app, request, session
from sqlalchemy.exc import IntegrityError

from extensions import db
from model.model import iso, utcnow
from repository import (
    admin_repository,
    coin_repository,
    gift_item_repository,
    live_stream_repository,
    participant_repository,
    payout_repository,
    purchase_repository,
    referral_repository,
    report_repository,
    transaction_repository,
    user_repository,
    wallet_repository,
)
from services import (
    app_config_service,
    coin_service,
    exchange_rate_service,
    live_stream_service,
    notification_service,
    payout_service,
    realtime_service,
    wallet_service,
)
from services.api_service import ApiError

SESSION_KEY = "admin_auth"

# --- Login protection: too many wrong passwords from one address locks it for a while ---
MAX_FAILED_LOGINS = 8
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_LOCK_SECONDS = 15 * 60
_login_lock = threading.Lock()
_failed_logins = {}  # client address -> {"count", "first", "locked_until"}

# Which status a withdrawal may move to next (manual payout flow)
WITHDRAWAL_TRANSITIONS = {
    "pending": ("approved", "processing", "completed", "rejected"),
    "approved": ("processing", "completed", "rejected"),
    "processing": ("completed", "rejected"),
    "completed": (),
    "rejected": (),
}

WITHDRAWAL_MESSAGES = {
    "approved": ("Withdrawal approved", "Your withdrawal request was approved and will be processed soon."),
    "processing": ("Withdrawal processing", "Your withdrawal is being processed."),
    "completed": ("Withdrawal completed", "Your withdrawal has been paid out."),
    "rejected": ("Withdrawal rejected", "Your withdrawal was rejected and the diamonds were returned to your wallet."),
}

STREAM_FILTERS = {
    "active": ("created", "live"),
    "live": ("live",),
    "ended": ("ended",),
    "all": None,
}

# The settings an admin may change. Defaults live in wallet_repository.DEFAULT_SETTINGS.
SETTING_DEFINITIONS = {
    "coins_per_diamond_earned": {
        "label": "Coins of gifts per diamond earned",
        "help": "Coins' worth of gifts a person must receive to earn 1 diamond.",
        "kind": "int",
        "maximum": 1_000_000,
    },
    "diamond_to_coins": {
        "label": "Coins per diamond (conversion)",
        "help": "Coins a person gets for 1 diamond when they use diamonds to buy coins or gifts. Keep it at or below the line above.",
        "kind": "int",
        "maximum": 1_000_000,
    },
    "usd_per_diamond": {
        "label": "USD value of 1 diamond",
        "help": "What 1 diamond is worth when a user withdraws (up to 4 decimals).",
        "kind": "decimal",
        "places": 4,
        "maximum": "100000",
    },
    "max_participants": {
        "label": "Max people on stage",
        "help": "Host plus guests per live stream. Applies to new streams only.",
        "kind": "int",
        "maximum": 100,
    },
    "referral_percent": {
        "label": "Referral reward (%)",
        "help": "Percent of a referred user's first coin purchase paid to their referrer.",
        "kind": "int",
        "maximum": 100,
    },
}
PRODUCT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.\-]{1,100}$")


# ===========================================================================
# Admin login and session
# ===========================================================================
def _configured_credentials():
    email = (os.environ.get("ADMIN_EMAIL") or "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD") or ""
    return email, password


def _session_max_age_seconds():
    try:
        hours = int(os.environ.get("ADMIN_SESSION_HOURS", 8))
    except ValueError:
        hours = 8
    return max(hours, 1) * 3600


def _fingerprint(password):
    """Ties a session to the current password, so changing ADMIN_PASSWORD logs everyone out."""
    key = str(current_app.config["SECRET_KEY"]).encode("utf-8")
    return hmac.new(key, password.encode("utf-8"), hashlib.sha256).hexdigest()


def _client_key():
    # Behind one proxy (Render, Railway, Nginx...) the last X-Forwarded-For entry is the real client
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        last = forwarded.split(",")[-1].strip()
        if last:
            return last
    return request.remote_addr or "unknown"


def _check_not_locked(client):
    now = time.time()
    with _login_lock:
        entry = _failed_logins.get(client)
        if entry and entry["locked_until"] > now:
            raise ApiError("Too many failed attempts. Try again in a few minutes.", 429, "too_many_attempts")


def _register_failure(client):
    now = time.time()
    with _login_lock:
        entry = _failed_logins.get(client)
        if not entry or now - entry["first"] > LOGIN_WINDOW_SECONDS:
            entry = {"count": 0, "first": now, "locked_until": 0}
        entry["count"] += 1
        if entry["count"] >= MAX_FAILED_LOGINS:
            entry["locked_until"] = now + LOGIN_LOCK_SECONDS
            entry["count"] = 0
            entry["first"] = now
        _failed_logins[client] = entry
        if len(_failed_logins) > 1000:  # keep the table small
            for key in [
                k for k, v in _failed_logins.items()
                if v["locked_until"] < now and now - v["first"] > LOGIN_WINDOW_SECONDS
            ]:
                _failed_logins.pop(key, None)


def _clear_failures(client):
    with _login_lock:
        _failed_logins.pop(client, None)


def login(email, password):
    client = _client_key()
    _check_not_locked(client)

    admin_email, admin_password = _configured_credentials()
    if not admin_email or not admin_password:
        raise ApiError(
            "Admin login is not set up. Add ADMIN_EMAIL and ADMIN_PASSWORD to the server environment.",
            503,
            "admin_not_configured",
        )

    # Both comparisons always run (constant time), so the response never reveals which one was wrong
    email_ok = hmac.compare_digest(str(email or "").strip().lower().encode("utf-8"), admin_email.encode("utf-8"))
    password_ok = hmac.compare_digest(str(password or "").encode("utf-8"), admin_password.encode("utf-8"))
    if not (email_ok and password_ok):
        _register_failure(client)
        raise ApiError("Invalid email or password.", 401, "invalid_credentials")

    _clear_failures(client)
    session.clear()
    session[SESSION_KEY] = {"email": admin_email, "at": int(time.time()), "fp": _fingerprint(admin_password)}
    return {"email": admin_email}


def logout():
    session.clear()
    return {}


def current_admin():
    """The logged-in admin ({"email": ...}) or None."""
    data = session.get(SESSION_KEY)
    if not isinstance(data, dict):
        return None
    admin_email, admin_password = _configured_credentials()
    if not admin_email or not admin_password:
        return None
    try:
        started = int(data.get("at", 0))
    except (TypeError, ValueError):
        return None
    if time.time() - started > _session_max_age_seconds():
        session.pop(SESSION_KEY, None)
        return None
    if data.get("email") != admin_email or not hmac.compare_digest(
        str(data.get("fp", "")), _fingerprint(admin_password)
    ):
        return None
    return {"email": admin_email}


def require_admin():
    admin = current_admin()
    if not admin:
        raise ApiError("Please log in as admin.", 401, "admin_auth_required")
    return admin


# ===========================================================================
# Small helpers
# ===========================================================================
def _page_result(key, items, total, page, per_page):
    return {key: items, "total": total, "page": page, "per_page": per_page}


def _user_brief(user):
    return {"id": user.id, "username": user.username, "email": user.email}


def _money(value):
    return str(Decimal(str(value)).quantize(Decimal("0.01")))


def _user_row(user, wallet, profile, coins_purchased, purchase_count):
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "country": profile.country if profile else None,
        "is_active": user.is_active,
        "created_at": iso(user.created_at),
        "coins": wallet.coins if wallet else 0,
        "flowers": wallet.flowers if wallet else 0,
        "diamonds": wallet.diamonds if wallet else 0,
        "coins_purchased": int(coins_purchased or 0),
        "purchase_count": int(purchase_count or 0),
    }


def _parse_int(raw, label, minimum=1, maximum=None):
    if isinstance(raw, (bool, float)):
        raise ApiError(f"{label} must be a whole number.", 400)
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ApiError(f"{label} must be a whole number.", 400)
    if value < minimum:
        raise ApiError(f"{label} must be at least {minimum}.", 400)
    if maximum is not None and value > maximum:
        raise ApiError(f"{label} can be at most {maximum}.", 400)
    return value


def _parse_decimal(raw, label, places, maximum):
    """Returns the cleaned number as text (settings are stored as text)."""
    if isinstance(raw, bool):
        raise ApiError(f"{label} must be a number.", 400)
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise ApiError(f"{label} must be a number.", 400)
    if not value.is_finite() or value <= 0:
        raise ApiError(f"{label} must be greater than zero.", 400)
    if value.as_tuple().exponent < -places:
        raise ApiError(f"{label} can have at most {places} decimal places.", 400)
    if value > Decimal(str(maximum)):
        raise ApiError(f"{label} is too large.", 400)
    return format(value, "f")


# ===========================================================================
# Overview
# ===========================================================================
def get_overview():
    now = utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    coins_total, purchases_total = admin_repository.coins_purchased()
    coins_today, _ = admin_repository.coins_purchased(today)
    coins_7d, _ = admin_repository.coins_purchased(now - timedelta(days=7))
    coins_30d, _ = admin_repository.coins_purchased(now - timedelta(days=30))
    stats = admin_repository.withdrawal_stats()

    def withdrawals(*statuses):
        count = sum(stats.get(status, (0, Decimal("0")))[0] for status in statuses)
        usd = sum((stats.get(status, (0, Decimal("0")))[1] for status in statuses), Decimal("0"))
        return {"count": count, "usd": _money(usd)}

    return {
        "pending_withdrawals": withdrawals("pending")["count"],
        "new_reports": report_repository.count_new(),
        "users": {
            "total": admin_repository.count_users(),
            "new_7d": admin_repository.count_users(now - timedelta(days=7)),
        },
        "live_now": admin_repository.count_streams_with_status("live"),
        "coins": {
            "total": coins_total,
            "today": coins_today,
            "last_7d": coins_7d,
            "last_30d": coins_30d,
            "purchases": purchases_total,
        },
        "withdrawals": {
            "pending": withdrawals("pending"),
            "in_progress": withdrawals("approved", "processing"),
            "completed": withdrawals("completed"),
            "rejected": withdrawals("rejected"),
        },
        "by_product": [
            {"product_id": product_id, "purchases": count, "coins": coins}
            for product_id, count, coins in admin_repository.purchases_by_product()
        ],
    }


# ===========================================================================
# Users
# ===========================================================================
def list_users(search, page, per_page):
    rows, total = admin_repository.list_users(search, per_page, (page - 1) * per_page)
    return _page_result("users", [_user_row(*row) for row in rows], total, page, per_page)


def get_user(user_id):
    row = admin_repository.get_user_row(user_id)
    if not row:
        raise ApiError("User not found.", 404)
    user, wallet, profile = row[0], row[1], row[2]
    data = _user_row(*row)
    stream = live_stream_repository.get_active_stream_for_host(user.id)
    data.update(
        {
            "bio": profile.bio if profile else None,
            "suspension_reason": user.suspension_reason,
            "coins_toward_next_diamond": wallet.diamond_remainder if wallet else 0,
            "referral_code": user.referral_code,
            "referred_by": user.referred_by.username if user.referred_by else None,
            "referrals_count": referral_repository.count_referrals(user.id),
            "live_stream": {"id": stream.id, "title": stream.title, "status": stream.status} if stream else None,
            "recent_purchases": [item.to_dict() for item in purchase_repository.list_purchases(user.id, 10, 0)],
            "recent_withdrawals": [item.to_dict() for item in payout_repository.list_withdrawals(user.id, 10, 0)],
            "recent_transactions": [item.to_dict() for item in transaction_repository.list_transactions(user.id, 15, 0)],
        }
    )
    return data


MAX_ADMIN_CREDIT = 10_000_000  # most coins one manual credit may add (protects against a typo)


def credit_user_coins(user_id, coins):
    """Adds coins to a user's wallet by hand. Shows up in the user's history as 'admin_credit'
    and the user gets a notification. Everything is saved in one database transaction."""
    amount = _parse_int(coins, "Coins", minimum=1, maximum=MAX_ADMIN_CREDIT)
    user = admin_repository.get_user_row(user_id)
    if not user:
        raise ApiError("User not found.", 404)
    if not user[0].is_active:
        raise ApiError("This account is suspended, so it cannot be credited.", 409, "account_suspended")

    wallet = wallet_service.lock_wallets([user_id])[user_id]  # locks the balance while we change it
    reference = wallet_service.new_reference("admin_credit")
    coin_service.add_coins(wallet, amount, "admin_credit", reference, "Coins credited by admin")
    notification_service.create_notification(
        user_id, "coins_credited", "Coins added", f"{amount:,} coins were added to your wallet."
    )
    db.session.commit()

    result = get_user(user_id)
    result["credited"] = amount
    return result


# ===========================================================================
# Suspension
# ===========================================================================
def suspend_user(user_id, reason):
    """Blocks the account at once: ends their live, takes them off other lives and logs their phones out."""
    reason = str(reason or "").strip()
    if len(reason) > 255:
        raise ApiError("The reason can be at most 255 characters.", 400)
    user = user_repository.get_user_by_id(user_id)
    if not user:
        raise ApiError("User not found.", 404)
    if not user.is_active:
        raise ApiError("This account is already suspended.", 409, "same_status")

    user.is_active = False
    user.suspension_reason = reason or None
    report_repository.resolve_open_reports(user_id, "suspended", utcnow())
    db.session.commit()

    live_stream_service.remove_from_all_lives(user_id)
    realtime_service.queue_disconnect_user(user_id)
    return get_user(user_id)


def unsuspend_user(user_id):
    user = user_repository.get_user_by_id(user_id)
    if not user:
        raise ApiError("User not found.", 404)
    user.is_active = True
    user.suspension_reason = None
    db.session.commit()
    return get_user(user_id)


# ===========================================================================
# Live stream reports
# ===========================================================================
def _report_dict(report):
    target = report.reported_user or report.host
    return {
        "id": report.id,
        "stream_id": report.stream_id,
        "stream_status": report.stream.status,
        "reason": report.reason,
        "details": report.details,
        "status": report.status,
        "created_at": iso(report.created_at),
        "reporter": _user_brief(report.reporter),
        "host": dict(_user_brief(report.host), is_active=report.host.is_active),
        # Who the report is about: the host (a report of the live) or a viewer/guest (reported by the host)
        "target": dict(_user_brief(target), is_active=target.is_active),
        "about_host": report.reported_user_id is None,
    }


def list_reports(status, page, per_page):
    status = str(status or "").strip().lower()
    if status in ("", "all"):
        status = None
    elif status not in ("new", "suspended", "dismissed"):
        raise ApiError("Invalid status filter.", 400)
    rows, total = report_repository.list_reports(status, per_page, (page - 1) * per_page)
    result = _page_result("reports", [_report_dict(row) for row in rows], total, page, per_page)
    result["new_count"] = report_repository.count_new()
    return result


def dismiss_report(report_id):
    report = report_repository.get_report(report_id, lock=True)
    if not report:
        raise ApiError("Report not found.", 404)
    if report.status != "new":
        raise ApiError("This report has already been handled.", 409, "same_status")
    report.status = "dismissed"
    report.resolved_at = utcnow()
    db.session.commit()
    return {"report_id": report.id, "status": report.status}


# ===========================================================================
# Coin purchases
# ===========================================================================
def list_purchases(search, page, per_page):
    rows, total = admin_repository.list_purchases(search, per_page, (page - 1) * per_page)
    items = []
    for purchase, user in rows:
        item = purchase.to_dict()
        item["user"] = _user_brief(user)
        items.append(item)
    coins_total, purchases_total = admin_repository.coins_purchased()
    result = _page_result("purchases", items, total, page, per_page)
    result["summary"] = {
        "coins_total": coins_total,
        "purchases_total": purchases_total,
        "by_product": [
            {"product_id": product_id, "purchases": count, "coins": coins}
            for product_id, count, coins in admin_repository.purchases_by_product()
        ],
    }
    return result


# ===========================================================================
# Withdrawals (processed manually)
# ===========================================================================
def _payment_method_dict(method):
    """Full bank details (not masked): the admin needs them to pay the user by hand."""
    if not method:
        return None
    return {
        "country": method.country,
        "currency": method.currency,
        "account_name": method.account_name,
        "bank_name": method.bank_name,
        "account_number": method.account_number,
        "swift_code": method.swift_code,
        "routing_number": method.routing_number,
        "extra_details": method.extra_details,
    }


def _indicative_local_amount(withdrawal, method):
    """What the payout is worth in the user's currency at today's market rate (for the admin to pay).

    Only for requests that still need paying. Returns (currency, amount text) or (None, None).
    """
    if withdrawal.status in ("completed", "rejected") or not method:
        return None, None
    currency = str(method.currency or "").upper()
    rate = exchange_rate_service.get_rate(currency)
    if not rate:
        return None, None
    amount = (Decimal(str(withdrawal.usd_amount)) * rate).quantize(Decimal("0.01"))
    return currency, str(amount)


def _withdrawal_dict(withdrawal, user, method):
    data = withdrawal.to_dict()
    data["allowed_statuses"] = list(WITHDRAWAL_TRANSITIONS.get(withdrawal.status, ()))
    data["user"] = _user_brief(user)
    data["payment_method"] = _payment_method_dict(method)
    currency, amount = _indicative_local_amount(withdrawal, method)
    data["live_currency"] = currency
    data["live_local_amount"] = amount
    return data


def get_withdrawal(withdrawal_id):
    row = admin_repository.get_withdrawal_row(withdrawal_id)
    if not row:
        raise ApiError("Withdrawal not found.", 404)
    return {"withdrawal": _withdrawal_dict(*row)}


def list_withdrawals(status, page, per_page):
    status = str(status or "").strip().lower()
    if status in ("", "all"):
        status = None
    elif status not in payout_service.WITHDRAWAL_STATUSES:
        raise ApiError("Invalid status filter.", 400)
    rows, total = admin_repository.list_withdrawals(status, per_page, (page - 1) * per_page)
    return _page_result("withdrawals", [_withdrawal_dict(*row) for row in rows], total, page, per_page)


def update_withdrawal(withdrawal_id, new_status, note):
    new_status = str(new_status or "").strip().lower()
    if new_status not in payout_service.WITHDRAWAL_STATUSES:
        raise ApiError("Invalid withdrawal status.", 400)
    note = str(note).strip() if note is not None else ""
    if len(note) > 255:
        raise ApiError("The note can be at most 255 characters.", 400)

    # Lock the row, check the move is allowed, then reuse the existing payout logic
    # (a rejection there refunds the diamonds to the user's wallet).
    withdrawal = payout_repository.get_withdrawal(withdrawal_id, lock=True)
    if not withdrawal:
        raise ApiError("Withdrawal not found.", 404)
    if new_status == withdrawal.status:
        raise ApiError(f"This withdrawal is already {new_status}.", 409, "same_status")
    if new_status not in WITHDRAWAL_TRANSITIONS.get(withdrawal.status, ()):
        raise ApiError(f"A {withdrawal.status} withdrawal cannot be changed to {new_status}.", 409, "invalid_transition")
    user_id = withdrawal.user_id

    payout_service.update_withdrawal_status(withdrawal_id, new_status, note or None)

    # Tell the user (the previous call already committed, so commit again for the notification)
    title, body = WITHDRAWAL_MESSAGES[new_status]
    if new_status == "rejected" and note:
        body = f"{body} Reason: {note}"
    notification_service.create_notification(user_id, "withdrawal_update", title, body[:300])
    db.session.commit()

    return get_withdrawal(withdrawal_id)


# ===========================================================================
# Live streams
# ===========================================================================
def list_live_streams(status, page, per_page):
    status = str(status or "active").strip().lower()
    if status not in STREAM_FILTERS:
        raise ApiError("Invalid status filter.", 400)
    rows, total = admin_repository.list_streams(STREAM_FILTERS[status], per_page, (page - 1) * per_page)
    counts = participant_repository.audience_count_map([stream.id for stream, _ in rows])
    items = []
    for stream, host in rows:
        items.append(
            {
                "id": stream.id,
                "title": stream.title,
                "status": stream.status,
                "like_count": stream.like_count,
                "viewer_count": counts.get(stream.id, 0),
                "max_participants": stream.max_participants,
                "created_at": iso(stream.created_at),
                "started_at": iso(stream.started_at),
                "ended_at": iso(stream.ended_at),
                "host": _user_brief(host),
            }
        )
    return _page_result("streams", items, total, page, per_page)


def end_live_stream(stream_id):
    """Force-ends a stream. Uses the same code as the host pressing "End" (VideoSDK room, sockets, viewers)."""
    stream = live_stream_repository.get_stream(stream_id)
    if not stream:
        raise ApiError("Live stream not found.", 404)
    if stream.status == "ended":
        raise ApiError("This live stream has already ended.", 409, "stream_ended")
    host_id = stream.host_id
    live_stream_service.end_stream(stream.id, host_id)
    notification_service.create_notification(
        host_id, "stream_ended_by_admin", "Live stream ended", "Your live stream was ended by an administrator."
    )
    db.session.commit()
    return {"stream_id": stream_id, "status": "ended"}


# ===========================================================================
# Settings, exchange rates and coin packages
# ===========================================================================
def get_settings():
    stored = admin_repository.all_settings()
    settings = []
    for name, definition in SETTING_DEFINITIONS.items():
        default = wallet_repository.DEFAULT_SETTINGS[name]
        row = stored.get(name)
        settings.append(
            {
                "name": name,
                "label": definition["label"],
                "help": definition["help"],
                "kind": definition["kind"],
                "value": row.value if row else default,
                "default": default,
                "is_custom": row is not None,
            }
        )
    # Currency conversion is automatic (live market rates), so there is nothing to type in here
    return {"settings": settings, "live_rates": exchange_rate_service.get_status()}


def update_settings(data):
    values = data.get("settings")
    if not isinstance(values, dict) or not values:
        raise ApiError("Send the settings you want to change.", 400)

    cleaned = {}
    for raw_name, raw_value in values.items():
        name = str(raw_name)
        definition = SETTING_DEFINITIONS.get(name)
        if definition:
            if definition["kind"] == "int":
                cleaned[name] = str(_parse_int(raw_value, definition["label"], 1, definition["maximum"]))
            else:
                cleaned[name] = _parse_decimal(
                    raw_value, definition["label"], definition["places"], definition["maximum"]
                )
        else:
            raise ApiError(f"Unknown setting: {name}", 400)

    # Diamonds must never buy more coins than they earn, or two accounts could print coins by trading gifts
    stored = admin_repository.all_settings()

    def current(name):
        if name in cleaned:
            return int(cleaned[name])
        row = stored.get(name)
        return int(row.value if row else wallet_repository.DEFAULT_SETTINGS[name])

    if current("diamond_to_coins") > current("coins_per_diamond_earned"):
        raise ApiError(
            "Coins per diamond (conversion) cannot be higher than the coins of gifts needed to earn a diamond.", 400
        )

    for name, value in cleaned.items():
        wallet_repository.set_setting(name, value)
    db.session.commit()
    return get_settings()


# ===========================================================================
# Gift items (flower, crown, rocket, ring): the admin sets each one's price
# ===========================================================================
def _gift_item_dict(item):
    return {
        "id": item.id,
        "code": item.code,
        "name": item.name,
        "coin_cost": item.coin_cost,
        "is_active": item.is_active,
        "sort_order": item.sort_order,
    }


def list_gift_items():
    gift_item_repository.ensure_defaults()
    return {
        "diamond_to_coins": wallet_service.get_setting_int("diamond_to_coins"),
        "items": [_gift_item_dict(i) for i in gift_item_repository.list_items(only_active=False)],
    }


def update_gift_item(item_id, data):
    item = gift_item_repository.get_item(item_id)
    if not item:
        raise ApiError("Gift item not found.", 404)
    if "coin_cost" in data:
        item.coin_cost = _parse_int(data["coin_cost"], "Price (coins)", 1, 1_000_000)
    if "name" in data:
        name = str(data["name"] or "").strip()
        if not 2 <= len(name) <= 40:
            raise ApiError("Name must be between 2 and 40 characters.", 400)
        item.name = name
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise ApiError("is_active must be true or false.", 400)
        item.is_active = data["is_active"]
    if "sort_order" in data:
        item.sort_order = _parse_int(data["sort_order"], "Sort order", 0, 10000)
    db.session.commit()
    return list_gift_items()


def _package_dict(package):
    return {
        "id": package.id,
        "product_id": package.product_id,
        "coins": package.coins,
        "is_active": package.is_active,
        "sort_order": package.sort_order,
    }


def list_packages():
    coin_service.ensure_default_packages()
    return {"packages": [_package_dict(package) for package in admin_repository.list_all_packages()]}


def create_package(data):
    coin_service.ensure_default_packages()
    product_id = str(data.get("product_id") or "").strip()
    if not PRODUCT_ID_PATTERN.match(product_id):
        raise ApiError("Product id can only use letters, numbers, dots, dashes and underscores.", 400)
    coins = _parse_int(data.get("coins"), "Coins", 1, 1_000_000)
    if admin_repository.get_package_by_product(product_id):
        raise ApiError("A package with this product id already exists.", 409, "package_exists")
    try:
        coin_repository.create_package(product_id, coins, admin_repository.next_package_sort_order())
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("A package with this product id already exists.", 409, "package_exists")
    return list_packages()


def update_package(package_id, data):
    package = admin_repository.get_package(package_id)
    if not package:
        raise ApiError("Package not found.", 404)
    if "coins" in data:
        package.coins = _parse_int(data["coins"], "Coins", 1, 1_000_000)
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            raise ApiError("is_active must be true or false.", 400)
        package.is_active = data["is_active"]
    if "sort_order" in data:
        package.sort_order = _parse_int(data["sort_order"], "Sort order", 0, 10000)
    db.session.commit()
    return list_packages()

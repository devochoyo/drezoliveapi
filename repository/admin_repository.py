"""Database queries used by the admin dashboard only.

Normal app code never imports this file. Everything here only reads data, except the small
settings / coin package helpers at the bottom (the calling service commits).
"""
from decimal import Decimal

from sqlalchemy import func, or_

from extensions import db
from model.model import (
    AppSetting,
    CoinPackage,
    LiveStream,
    PaymentMethod,
    Profile,
    Purchase,
    User,
    Wallet,
    Withdrawal,
)


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
def count_users(since=None):
    query = db.session.query(func.count(User.id))
    if since is not None:
        query = query.filter(User.created_at >= since)
    return query.scalar() or 0


def count_streams_with_status(status):
    return db.session.query(func.count(LiveStream.id)).filter(LiveStream.status == status).scalar() or 0


def coins_purchased(since=None):
    """(total coins, number of purchases) of completed purchases, optionally only since a date."""
    query = db.session.query(
        func.coalesce(func.sum(Purchase.coins), 0), func.count(Purchase.id)
    ).filter(Purchase.status == "completed")
    if since is not None:
        query = query.filter(Purchase.created_at >= since)
    coins, count = query.one()
    return int(coins), int(count)


def purchases_by_product():
    """[(product_id, purchase count, coins)] with the biggest coin total first."""
    total_coins = func.coalesce(func.sum(Purchase.coins), 0)
    rows = (
        db.session.query(Purchase.product_id, func.count(Purchase.id), total_coins)
        .filter(Purchase.status == "completed")
        .group_by(Purchase.product_id)
        .order_by(total_coins.desc())
        .all()
    )
    return [(product_id, int(count), int(coins)) for product_id, count, coins in rows]


def withdrawal_stats():
    """{status: (number of withdrawals, total USD)}"""
    rows = (
        db.session.query(
            Withdrawal.status, func.count(Withdrawal.id), func.coalesce(func.sum(Withdrawal.usd_amount), 0)
        )
        .group_by(Withdrawal.status)
        .all()
    )
    return {status: (int(count), Decimal(str(total))) for status, count, total in rows}


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
def _user_filter(search):
    if not search:
        return None
    pattern = f"%{search}%"
    conditions = [User.full_name.ilike(pattern), User.username.ilike(pattern), User.email.ilike(pattern)]
    if search.isascii() and search.isdigit() and len(search) < 10:
        conditions.append(User.id == int(search))
    return or_(*conditions)


def _user_query():
    """One row per user: (User, Wallet, Profile, coins purchased, number of purchases)."""
    purchased = (
        db.session.query(
            Purchase.user_id.label("user_id"),
            func.coalesce(func.sum(Purchase.coins), 0).label("coins_purchased"),
            func.count(Purchase.id).label("purchase_count"),
        )
        .filter(Purchase.status == "completed")
        .group_by(Purchase.user_id)
        .subquery()
    )
    return (
        db.session.query(
            User,
            Wallet,
            Profile,
            func.coalesce(purchased.c.coins_purchased, 0),
            func.coalesce(purchased.c.purchase_count, 0),
        )
        .select_from(User)
        .outerjoin(Wallet, Wallet.user_id == User.id)
        .outerjoin(Profile, Profile.user_id == User.id)
        .outerjoin(purchased, purchased.c.user_id == User.id)
    )


def list_users(search, limit, offset):
    condition = _user_filter(search)
    count_query = db.session.query(func.count(User.id))
    query = _user_query()
    if condition is not None:
        count_query = count_query.filter(condition)
        query = query.filter(condition)
    total = count_query.scalar() or 0
    rows = query.order_by(User.id.desc()).limit(limit).offset(offset).all()
    return rows, total


def get_user_row(user_id):
    return _user_query().filter(User.id == user_id).first()


# ---------------------------------------------------------------------------
# Coin purchases
# ---------------------------------------------------------------------------
def _purchase_filter(search):
    if not search:
        return None
    pattern = f"%{search}%"
    return or_(
        User.full_name.ilike(pattern),
        User.username.ilike(pattern),
        User.email.ilike(pattern),
        Purchase.order_id.ilike(pattern),
        Purchase.product_id.ilike(pattern),
    )


def list_purchases(search, limit, offset):
    condition = _purchase_filter(search)
    query = db.session.query(Purchase, User).select_from(Purchase).join(User, User.id == Purchase.user_id)
    count_query = (
        db.session.query(func.count(Purchase.id)).select_from(Purchase).join(User, User.id == Purchase.user_id)
    )
    if condition is not None:
        query = query.filter(condition)
        count_query = count_query.filter(condition)
    total = count_query.scalar() or 0
    rows = query.order_by(Purchase.id.desc()).limit(limit).offset(offset).all()
    return rows, total


# ---------------------------------------------------------------------------
# Withdrawals
# ---------------------------------------------------------------------------
def _withdrawal_query():
    """(Withdrawal, User, PaymentMethod or None)"""
    return (
        db.session.query(Withdrawal, User, PaymentMethod)
        .select_from(Withdrawal)
        .join(User, User.id == Withdrawal.user_id)
        .outerjoin(PaymentMethod, PaymentMethod.id == Withdrawal.payment_method_id)
    )


def list_withdrawals(status, limit, offset):
    query = _withdrawal_query()
    count_query = db.session.query(func.count(Withdrawal.id))
    if status:
        query = query.filter(Withdrawal.status == status)
        count_query = count_query.filter(Withdrawal.status == status)
    total = count_query.scalar() or 0
    rows = query.order_by(Withdrawal.id.desc()).limit(limit).offset(offset).all()
    return rows, total


def get_withdrawal_row(withdrawal_id):
    return _withdrawal_query().filter(Withdrawal.id == withdrawal_id).first()


# ---------------------------------------------------------------------------
# Live streams
# ---------------------------------------------------------------------------
def list_streams(statuses, limit, offset):
    """statuses is a tuple like ("created", "live"), or None for every stream."""
    query = db.session.query(LiveStream, User).select_from(LiveStream).join(User, User.id == LiveStream.host_id)
    count_query = db.session.query(func.count(LiveStream.id))
    if statuses:
        query = query.filter(LiveStream.status.in_(list(statuses)))
        count_query = count_query.filter(LiveStream.status.in_(list(statuses)))
    total = count_query.scalar() or 0
    rows = query.order_by(LiveStream.id.desc()).limit(limit).offset(offset).all()
    return rows, total


# ---------------------------------------------------------------------------
# Settings (the caller commits)
# ---------------------------------------------------------------------------
def all_settings():
    return {row.name: row for row in AppSetting.query.all()}


def exchange_rate_rows():
    return (
        AppSetting.query.filter(AppSetting.name.startswith("usd_to_", autoescape=True))
        .order_by(AppSetting.name)
        .all()
    )


def delete_setting(name):
    row = db.session.get(AppSetting, name)
    if not row:
        return False
    db.session.delete(row)
    db.session.flush()
    return True


# ---------------------------------------------------------------------------
# Coin packages (the caller commits)
# ---------------------------------------------------------------------------
def list_all_packages():
    return CoinPackage.query.order_by(CoinPackage.sort_order, CoinPackage.coins).all()


def get_package(package_id):
    return db.session.get(CoinPackage, package_id)


def get_package_by_product(product_id):
    return CoinPackage.query.filter_by(product_id=product_id).first()


def next_package_sort_order():
    highest = db.session.query(func.max(CoinPackage.sort_order)).scalar()
    return 0 if highest is None else highest + 1

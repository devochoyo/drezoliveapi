"""Wallet balances, transaction history and the configurable conversion rates."""
import uuid
from decimal import Decimal, InvalidOperation

from repository import gift_stock_repository, transaction_repository, wallet_repository
from services.api_service import ApiError


def new_reference(prefix):
    """A short id that groups all wallet rows created by one operation."""
    return f"{prefix}:{uuid.uuid4().hex[:16]}"


def get_setting_int(name):
    try:
        value = int(wallet_repository.get_setting(name))
    except (TypeError, ValueError):
        raise ApiError(f"Server setting '{name}' is invalid.", 500)
    if value < 1:
        raise ApiError(f"Server setting '{name}' must be at least 1.", 500)
    return value


def get_setting_decimal(name):
    try:
        value = Decimal(str(wallet_repository.get_setting(name)))
    except (InvalidOperation, TypeError):
        raise ApiError(f"Server setting '{name}' is invalid.", 500)
    if value <= 0:
        raise ApiError(f"Server setting '{name}' must be greater than zero.", 500)
    return value


def get_rates():
    return {
        "coins_per_diamond_earned": get_setting_int("coins_per_diamond_earned"),
        "diamond_to_coins": get_setting_int("diamond_to_coins"),
        "usd_per_diamond": str(get_setting_decimal("usd_per_diamond")),
        "max_participants": get_setting_int("max_participants"),
    }


def lock_wallets(user_ids):
    """Locks wallets for the rest of the transaction. Use before changing any balance."""
    wallets = wallet_repository.get_wallets_locked(user_ids)
    for user_id in set(user_ids):
        if user_id not in wallets:
            raise ApiError("Wallet not found.", 404)
    return wallets


def wallet_to_dict(wallet):
    return {
        "coins": wallet.coins,
        "flowers": wallet.flowers,
        "diamonds": wallet.diamonds,
        "coins_toward_next_diamond": wallet.diamond_remainder,
    }


def get_wallet_summary(user_id):
    wallet = wallet_repository.get_wallet(user_id)
    if not wallet:
        raise ApiError("Wallet not found.", 404)
    summary = wallet_to_dict(wallet)
    # The gifts the person owns: {"flower": 3, "golden_crown": 1}
    summary["gifts"] = dict(gift_stock_repository.all_for_user(user_id), flower=wallet.flowers)
    return summary


def list_transactions(user_id, page, per_page, asset=None):
    if asset and asset not in ("coins", "flowers", "diamonds"):
        raise ApiError("asset must be coins, flowers or diamonds.", 400)
    rows = transaction_repository.list_transactions(user_id, per_page, (page - 1) * per_page, asset)
    return {"transactions": [row.to_dict() for row in rows], "page": page, "per_page": per_page}

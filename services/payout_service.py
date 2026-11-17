"""Diamond withdrawals. Only diamonds can be withdrawn."""
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from extensions import db
from repository import payment_method_repository, payout_repository, wallet_repository
from services import diamond_service, payment_method_service, wallet_service
from services.api_service import ApiError

WITHDRAWAL_STATUSES = ("pending", "approved", "processing", "completed", "rejected")


def _money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_DOWN)


def _exchange_rate(currency):
    """Units of `currency` per 1 USD, read from the setting 'usd_to_<code>' (e.g. usd_to_ngn).

    Returns None when no rate has been configured by the administrator.
    """
    if not currency or currency == "USD":
        return None
    try:
        rate = Decimal(str(wallet_repository.get_setting("usd_to_" + currency.lower())))
    except (InvalidOperation, TypeError):
        return None
    return rate if rate > 0 else None


def _calculate(diamonds, currency):
    usd_rate = wallet_service.get_setting_decimal("usd_per_diamond")
    usd_amount = _money(usd_rate * diamonds)
    exchange_rate = _exchange_rate(currency)
    local_amount = _money(usd_amount * exchange_rate) if exchange_rate else None
    return usd_rate, usd_amount, exchange_rate, local_amount


def calculate_value(diamonds, currency=None):
    """Preview: what are these diamonds worth in USD and (if a rate is set) in local currency?"""
    currency = (currency or "").strip().upper() or None
    if currency and not (len(currency) == 3 and currency.isalpha()):
        raise ApiError("currency must be a 3-letter currency code.", 400)
    usd_rate, usd_amount, exchange_rate, local_amount = _calculate(diamonds, currency)
    return {
        "diamonds": diamonds,
        "usd_per_diamond": str(usd_rate),
        "usd_amount": str(usd_amount),
        "currency": currency,
        "exchange_rate": str(exchange_rate) if exchange_rate else None,
        "local_amount": str(local_amount) if local_amount is not None else None,
    }


def get_payout_summary(user_id):
    """Everything the Payout screen needs to decide which view to show."""
    wallet = wallet_service.get_wallet_summary(user_id)
    methods = payment_method_service.list_payment_methods(user_id)["payment_methods"]
    return {
        "diamonds": wallet["diamonds"],
        "usd_per_diamond": str(wallet_service.get_setting_decimal("usd_per_diamond")),
        "available_usd": str(_money(wallet_service.get_setting_decimal("usd_per_diamond") * wallet["diamonds"])),
        "has_payment_method": len(methods) > 0,
        "payment_methods": methods,
    }


def request_withdrawal(user_id, diamonds, payment_method_id):
    method = payment_method_repository.get_payment_method(payment_method_id)
    if not method or method.user_id != user_id:  # ownership check
        raise ApiError("Payment method not found.", 404)

    wallet = wallet_service.lock_wallets([user_id])[user_id]
    if diamonds > wallet.diamonds:
        raise ApiError("You cannot withdraw more diamonds than you have.", 402, "insufficient_diamonds")

    usd_rate, usd_amount, exchange_rate, local_amount = _calculate(diamonds, method.currency)
    if usd_amount <= 0:
        raise ApiError("This amount is too small to withdraw.", 400)

    # The diamonds leave the wallet right away so they cannot be spent twice
    reference = wallet_service.new_reference("withdrawal")
    diamond_service.spend_diamonds(wallet, diamonds, "withdrawal", reference, f"Withdrawal request: {diamonds} diamonds")
    local_currency = method.currency if local_amount is not None else None
    withdrawal = payout_repository.create_withdrawal(
        user_id, method.id, diamonds, usd_rate, usd_amount, local_currency, local_amount
    )
    db.session.commit()
    return {"withdrawal": withdrawal.to_dict(), "diamonds_left": wallet.diamonds}


def list_withdrawals(user_id, page, per_page):
    rows = payout_repository.list_withdrawals(user_id, per_page, (page - 1) * per_page)
    return {"withdrawals": [row.to_dict() for row in rows], "page": page, "per_page": per_page}


def get_withdrawal(user_id, withdrawal_id):
    withdrawal = payout_repository.get_withdrawal(withdrawal_id)
    if not withdrawal or withdrawal.user_id != user_id:
        raise ApiError("Withdrawal not found.", 404)
    return {"withdrawal": withdrawal.to_dict()}


def update_withdrawal_status(withdrawal_id, new_status, admin_note=None):
    """For the future admin area - no endpoint calls this yet.

    Rejecting a withdrawal gives the diamonds back to the user.
    """
    if new_status not in WITHDRAWAL_STATUSES:
        raise ApiError("Invalid withdrawal status.", 400)
    withdrawal = payout_repository.get_withdrawal(withdrawal_id, lock=True)
    if not withdrawal:
        raise ApiError("Withdrawal not found.", 404)
    if withdrawal.status == "rejected" and new_status != "rejected":
        raise ApiError("A rejected withdrawal cannot be reopened.", 409)

    if new_status == "rejected" and withdrawal.status != "rejected":
        if withdrawal.status == "completed":
            raise ApiError("A completed withdrawal cannot be rejected.", 409)
        wallet = wallet_service.lock_wallets([withdrawal.user_id])[withdrawal.user_id]
        diamond_service.add_diamonds(
            wallet, withdrawal.diamonds, "withdrawal_refund", wallet_service.new_reference("refund"), "Rejected withdrawal refund"
        )
    payout_repository.set_status(withdrawal, new_status, admin_note)
    db.session.commit()
    return {"withdrawal": withdrawal.to_dict()}

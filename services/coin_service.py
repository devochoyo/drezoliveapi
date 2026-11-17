"""Coin packages and coin balance changes."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from repository import coin_repository, transaction_repository
from services.api_service import ApiError

# Default packages. product_id must match the in-app product ids in Google Play Console.
DEFAULT_PACKAGE_COINS = [5, 10, 15, 20, 25, 30, 35, 40, 100, 500]


def ensure_default_packages():
    """Creates the default packages the first time they are needed."""
    if coin_repository.count_packages() > 0:
        return
    try:
        for index, coins in enumerate(DEFAULT_PACKAGE_COINS):
            coin_repository.create_package(f"coins_{coins}", coins, index)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()  # another request created them first - that's fine


def list_packages():
    ensure_default_packages()
    return {"packages": [package.to_dict() for package in coin_repository.list_active_packages()]}


def get_active_package(product_id):
    ensure_default_packages()
    return coin_repository.get_active_package(product_id)


def add_coins(wallet, amount, tx_type, reference, description):
    """The wallet must already be locked (wallet_service.lock_wallets)."""
    balance = coin_repository.change_coins(wallet, amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "coins", amount, balance, reference, description)


def spend_coins(wallet, amount, tx_type, reference, description):
    if wallet.coins < amount:
        raise ApiError("You do not have enough coins.", 402, "insufficient_coins")
    balance = coin_repository.change_coins(wallet, -amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "coins", -amount, balance, reference, description)

"""Coin packages and coin balance changes."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from repository import coin_repository, transaction_repository
from services import diamond_service, wallet_service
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


MAX_DIAMONDS_PER_CONVERSION = 1_000_000


def convert_diamonds(user_id, diamonds):
    """Turns diamonds into coins at the admin's rate (diamond_to_coins coins for each diamond)."""
    if diamonds > MAX_DIAMONDS_PER_CONVERSION:
        raise ApiError("That is too many diamonds for one conversion.", 400)
    wallet = wallet_service.lock_wallets([user_id])[user_id]
    rate = wallet_service.get_setting_int("diamond_to_coins")
    reference = wallet_service.new_reference("diamonds_to_coins")
    coins = diamonds * rate
    diamond_service.spend_diamonds(wallet, diamonds, "diamonds_to_coins", reference, f"Converted {diamonds} diamonds to coins")
    add_coins(wallet, coins, "diamonds_to_coins", reference, f"Converted {diamonds} diamonds to coins")
    db.session.commit()
    return {"diamonds_spent": diamonds, "coins_received": coins, "wallet": wallet_service.get_wallet_summary(user_id)}

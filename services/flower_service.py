"""Flower balance changes and buying flowers (with coins or diamonds)."""
from extensions import db
from repository import flower_repository, transaction_repository
from services import coin_service, diamond_service, wallet_service
from services.api_service import ApiError

MAX_FLOWERS_PER_PURCHASE = 10000


def add_flowers(wallet, amount, tx_type, reference, description):
    """The wallet must already be locked (wallet_service.lock_wallets)."""
    balance = flower_repository.change_flowers(wallet, amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "flowers", amount, balance, reference, description)


def spend_flowers(wallet, amount, tx_type, reference, description):
    if wallet.flowers < amount:
        # The app shows "insufficient flowers" and offers the Buy Flowers screen
        raise ApiError("You do not have enough flowers.", 402, "insufficient_flowers")
    balance = flower_repository.change_flowers(wallet, -amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "flowers", -amount, balance, reference, description)


def buy_flowers(user_id, quantity, pay_with):
    """pay_with is 'coins' (2 coins = 1 flower) or 'diamonds' (1 diamond = 1 flower)."""
    if quantity > MAX_FLOWERS_PER_PURCHASE:
        raise ApiError(f"You can buy at most {MAX_FLOWERS_PER_PURCHASE} flowers at once.", 400)
    if pay_with not in ("coins", "diamonds"):
        raise ApiError("pay_with must be 'coins' or 'diamonds'.", 400)

    wallet = wallet_service.lock_wallets([user_id])[user_id]
    reference = wallet_service.new_reference("flower_purchase")

    if pay_with == "coins":
        cost = quantity * wallet_service.get_setting_int("coins_per_flower")
        coin_service.spend_coins(wallet, cost, "flower_purchase", reference, f"Bought {quantity} flowers with coins")
    else:
        cost = quantity * wallet_service.get_setting_int("diamonds_per_flower")
        diamond_service.spend_diamonds(wallet, cost, "flower_purchase", reference, f"Bought {quantity} flowers with diamonds")

    add_flowers(wallet, quantity, "flower_purchase", reference, f"Bought {quantity} flowers")
    db.session.commit()
    return {"flowers_bought": quantity, "cost": cost, "paid_with": pay_with, "wallet": wallet_service.wallet_to_dict(wallet)}

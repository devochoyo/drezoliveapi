"""Flower balance changes (flowers are the gift that has its own balance in the wallet)."""
from repository import flower_repository, transaction_repository
from services.api_service import ApiError


def add_flowers(wallet, amount, tx_type, reference, description):
    """The wallet must already be locked (wallet_service.lock_wallets)."""
    balance = flower_repository.change_flowers(wallet, amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "flowers", amount, balance, reference, description)


def spend_flowers(wallet, amount, tx_type, reference, description):
    if wallet.flowers < amount:
        raise ApiError("You do not have enough flowers.", 402, "insufficient_flowers")
    balance = flower_repository.change_flowers(wallet, -amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "flowers", -amount, balance, reference, description)

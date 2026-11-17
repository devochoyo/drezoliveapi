"""Diamond balance changes and diamond earnings."""
from repository import diamond_repository, transaction_repository
from services import wallet_service
from services.api_service import ApiError


def add_diamonds(wallet, amount, tx_type, reference, description):
    """The wallet must already be locked (wallet_service.lock_wallets)."""
    balance = diamond_repository.change_diamonds(wallet, amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "diamonds", amount, balance, reference, description)


def spend_diamonds(wallet, amount, tx_type, reference, description):
    if wallet.diamonds < amount:
        raise ApiError("You do not have enough diamonds.", 402, "insufficient_diamonds")
    balance = diamond_repository.change_diamonds(wallet, -amount)
    transaction_repository.create_transaction(wallet.user_id, tx_type, "diamonds", -amount, balance, reference, description)


def earn_diamonds_from_flowers(wallet, flowers_received, reference):
    """Converts received flowers into diamonds (default: 2 flowers = 1 diamond).

    Leftover flowers are remembered in wallet.diamond_remainder, so receiving
    1 flower twice still adds up to 1 diamond. Returns the diamonds credited now.
    """
    flowers_per_diamond = wallet_service.get_setting_int("flowers_per_diamond")
    total = wallet.diamond_remainder + flowers_received
    diamonds = total // flowers_per_diamond
    diamond_repository.set_remainder(wallet, total % flowers_per_diamond)
    if diamonds > 0:
        add_diamonds(wallet, diamonds, "diamond_earned", reference, f"Earned from {flowers_received} flowers")
    return diamonds

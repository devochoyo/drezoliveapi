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


def earn_diamonds_from_coins(wallet, coins_received, reference):
    """Converts the coin value of received gifts into diamonds (default: 4 coins = 1 diamond).

    Leftover coins are remembered in wallet.diamond_remainder, so many small gifts still add up
    to whole diamonds. Returns the diamonds credited now.
    """
    coins_per_diamond = wallet_service.get_setting_int("coins_per_diamond_earned")
    total = wallet.diamond_remainder + coins_received
    diamonds = total // coins_per_diamond
    diamond_repository.set_remainder(wallet, total % coins_per_diamond)
    if diamonds > 0:
        add_diamonds(wallet, diamonds, "diamond_earned", reference, f"Earned from gifts worth {coins_received} coins")
    return diamonds

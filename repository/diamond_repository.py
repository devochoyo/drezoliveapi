"""Database functions for diamond balances."""
from extensions import db


# The wallet row must already be locked by the caller (see wallet_repository.get_wallets_locked)
def change_diamonds(wallet, amount):
    wallet.diamonds = wallet.diamonds + amount
    db.session.flush()
    return wallet.diamonds


def set_remainder(wallet, remainder):
    """Coins of gifts received that have not yet formed a whole diamond."""
    wallet.diamond_remainder = remainder
    db.session.flush()

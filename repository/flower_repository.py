"""Database functions for flower balances."""
from extensions import db


# The wallet row must already be locked by the caller (see wallet_repository.get_wallets_locked)
def change_flowers(wallet, amount):
    wallet.flowers = wallet.flowers + amount
    db.session.flush()
    return wallet.flowers

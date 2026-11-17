"""Database functions for coin packages and coin balances."""
from extensions import db
from model.model import CoinPackage


def count_packages():
    return CoinPackage.query.count()


def create_package(product_id, coins, sort_order):
    package = CoinPackage(product_id=product_id, coins=coins, sort_order=sort_order, is_active=True)
    db.session.add(package)
    db.session.flush()
    return package


def list_active_packages():
    return CoinPackage.query.filter_by(is_active=True).order_by(CoinPackage.sort_order, CoinPackage.coins).all()


def get_active_package(product_id):
    return CoinPackage.query.filter_by(product_id=product_id, is_active=True).first()


# The wallet row must already be locked by the caller (see wallet_repository.get_wallets_locked)
def change_coins(wallet, amount):
    wallet.coins = wallet.coins + amount
    db.session.flush()
    return wallet.coins

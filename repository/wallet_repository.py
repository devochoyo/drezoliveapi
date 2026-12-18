"""Database functions for wallets and the admin-changeable settings."""
from extensions import db
from model.model import AppSetting, Wallet

# Used whenever the app_settings table has no row for the setting.
# An administrator can override any of these by inserting/updating a row in app_settings.
DEFAULT_SETTINGS = {
    "coins_per_diamond_earned": "4",  # coins of gifts a person must receive to earn 1 diamond
    "diamond_to_coins": "4",  # coins 1 diamond buys (never above coins_per_diamond_earned)
    "usd_per_diamond": "0.20",
    "max_participants": "9",
    "referral_percent": "5",  # % of a referred person's first coin purchase paid to their referrer
    # "New version available" prompt (admin: App update page). update_version is the newest app build number.
    "update_enabled": "0",
    "update_url": "",
    "update_version": "0",
    # Live screen arrangement per number of people on stage (admin: Layouts page), as JSON {"2": "side", ...}
    "stage_layouts": "",
}


def create_wallet(user_id):
    wallet = Wallet(user_id=user_id, coins=0, flowers=0, diamonds=0, diamond_remainder=0)
    db.session.add(wallet)
    db.session.flush()
    return wallet


def get_wallet(user_id):
    return Wallet.query.filter_by(user_id=user_id).first()


def get_wallets_locked(user_ids):
    """Lock wallet rows until the transaction ends.

    Rows are always locked in ascending user_id order, so two requests touching
    the same wallets can never block each other forever (no deadlocks).
    Returns {user_id: wallet}.
    """
    wallets = (
        Wallet.query.filter(Wallet.user_id.in_(sorted(set(user_ids))))
        .order_by(Wallet.user_id)
        .with_for_update()
        .all()
    )
    return {wallet.user_id: wallet for wallet in wallets}


def get_setting(name):
    """Stored value if it exists, otherwise the default (or None for unknown settings)."""
    row = db.session.get(AppSetting, name)
    if row:
        return row.value
    return DEFAULT_SETTINGS.get(name)


def set_setting(name, value):
    row = db.session.get(AppSetting, name)
    if row:
        row.value = str(value)
    else:
        db.session.add(AppSetting(name=name, value=str(value)))
    db.session.flush()

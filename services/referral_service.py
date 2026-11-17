"""Referrals: referral codes, the first-purchase reward and the Referrals page data.

How it works: a new user may type a friend's referral code when registering. When that new user
makes their FIRST coin purchase, the friend (the referrer) gets referral_percent % of the coins
bought (default 5%). The reward is paid by the platform: the buyer still receives every coin
they paid for, nothing is deducted from them.
"""
import secrets

from model.model import iso
from repository import referral_repository, user_repository
from services import coin_service, notification_service, profile_service, wallet_service
from services.api_service import ApiError

# No 0/O or 1/I, so a code is easy to read and type
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


def generate_code():
    """A new referral code that no other user has."""
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if not user_repository.get_user_by_referral_code(code):
            return code


def find_referrer(referral_code):
    """Used at registration. Returns the owner of the code, or raises when the code is wrong."""
    referrer = user_repository.get_user_by_referral_code(referral_code)
    if not referrer or not referrer.is_active:
        raise ApiError("This referral code is not valid.", 400, "invalid_referral_code")
    return referrer


def get_referrer_id(user_id):
    """Id of the person who referred this user, or None."""
    user = user_repository.get_user_by_id(user_id)
    return user.referred_by_id if user else None


def calculate_reward(coins):
    """referral_percent % of the coins, rounded to the nearest coin (at least 1 coin)."""
    percent = wallet_service.get_setting_int("referral_percent")
    return max(1, (coins * percent + 50) // 100)


def reward_first_purchase(referrer_wallet, buyer_id, purchase):
    """Pays the referrer. Call it inside the purchase transaction, with BOTH wallets locked.

    Does nothing when this buyer already earned their referrer a reward (not their first purchase).
    """
    if referral_repository.get_reward_for_referred(buyer_id):
        return
    reward = calculate_reward(purchase.coins)
    buyer = user_repository.get_user_by_id(buyer_id)
    reference = wallet_service.new_reference("referral_reward")
    coin_service.add_coins(
        referrer_wallet, reward, "referral_reward", reference, f"Referral reward from {buyer.full_name}"
    )
    referral_repository.create_reward(referrer_wallet.user_id, buyer_id, purchase.id, reward)
    notification_service.create_notification(
        referrer_wallet.user_id,
        "referral_reward",
        "Referral reward",
        f"You earned {reward} coins because {buyer.full_name} made their first purchase.",
    )


def get_summary(user_id):
    user = user_repository.get_user_by_id(user_id)
    return {
        "referral_code": user.referral_code,
        "reward_percent": wallet_service.get_setting_int("referral_percent"),
        "total_referrals": referral_repository.count_referrals(user_id),
        "total_earned_coins": referral_repository.total_earned(user_id),
    }


def list_referrals(user_id, page, per_page):
    rows = referral_repository.list_referrals(user_id, per_page, (page - 1) * per_page)
    referrals = []
    for person, coins in rows:
        item = profile_service.user_brief(person)
        item["joined_at"] = iso(person.created_at)
        item["coins_earned"] = coins or 0  # 0 until they make their first purchase
        item["has_purchased"] = coins is not None
        referrals.append(item)
    return {"referrals": referrals, "page": page, "per_page": per_page}

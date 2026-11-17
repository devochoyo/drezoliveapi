"""Database functions for referrals and referral rewards."""
from sqlalchemy import func

from extensions import db
from model.model import ReferralReward, User


def create_reward(referrer_id, referred_id, purchase_id, coins):
    reward = ReferralReward(referrer_id=referrer_id, referred_id=referred_id, purchase_id=purchase_id, coins=coins)
    db.session.add(reward)
    db.session.flush()
    return reward


def get_reward_for_referred(referred_id):
    return ReferralReward.query.filter_by(referred_id=referred_id).first()


def count_referrals(referrer_id):
    return User.query.filter_by(referred_by_id=referrer_id).count()


def total_earned(referrer_id):
    total = db.session.query(func.coalesce(func.sum(ReferralReward.coins), 0)).filter(
        ReferralReward.referrer_id == referrer_id
    )
    return int(total.scalar())


def list_referrals(referrer_id, limit, offset):
    """Rows of (person, coins earned from them or None). Newest signup first."""
    return (
        db.session.query(User, ReferralReward.coins)
        .outerjoin(ReferralReward, ReferralReward.referred_id == User.id)
        .filter(User.referred_by_id == referrer_id)
        .order_by(User.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

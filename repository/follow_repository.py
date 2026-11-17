"""Database functions for following and blocking."""
from sqlalchemy import func, or_

from extensions import db
from model.model import BlockedUser, Follow, User


# --- Following --------------------------------------------------------------
def get_follow(follower_id, following_id):
    return Follow.query.filter_by(follower_id=follower_id, following_id=following_id).first()


def add_follow(follower_id, following_id):
    follow = Follow(follower_id=follower_id, following_id=following_id)
    db.session.add(follow)
    db.session.flush()
    return follow


def remove_follow(follow):
    db.session.delete(follow)
    db.session.flush()


def remove_follows_between(user_a, user_b):
    """Delete follows in both directions (used when blocking)."""
    Follow.query.filter(
        or_(
            (Follow.follower_id == user_a) & (Follow.following_id == user_b),
            (Follow.follower_id == user_b) & (Follow.following_id == user_a),
        )
    ).delete(synchronize_session=False)
    db.session.flush()


def count_followers(user_id):
    return Follow.query.filter_by(following_id=user_id).count()


def count_following(user_id):
    return Follow.query.filter_by(follower_id=user_id).count()


def list_followers(user_id, limit, offset):
    return (
        User.query.join(Follow, Follow.follower_id == User.id)
        .filter(Follow.following_id == user_id)
        .order_by(Follow.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def list_following(user_id, limit, offset):
    return (
        User.query.join(Follow, Follow.following_id == User.id)
        .filter(Follow.follower_id == user_id)
        .order_by(Follow.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def followers_count_map(user_ids):
    """{user_id: followers_count} for many users in a single query."""
    if not user_ids:
        return {}
    rows = (
        db.session.query(Follow.following_id, func.count(Follow.id))
        .filter(Follow.following_id.in_(user_ids))
        .group_by(Follow.following_id)
        .all()
    )
    return {user_id: count for user_id, count in rows}


def following_set(viewer_id, user_ids):
    """The subset of user_ids that viewer_id follows."""
    if not user_ids:
        return set()
    rows = (
        db.session.query(Follow.following_id)
        .filter(Follow.follower_id == viewer_id, Follow.following_id.in_(user_ids))
        .all()
    )
    return {row[0] for row in rows}


# --- Blocking ---------------------------------------------------------------
def get_block(blocker_id, blocked_id):
    return BlockedUser.query.filter_by(blocker_id=blocker_id, blocked_id=blocked_id).first()


def add_block(blocker_id, blocked_id):
    block = BlockedUser(blocker_id=blocker_id, blocked_id=blocked_id)
    db.session.add(block)
    db.session.flush()
    return block


def remove_block(block):
    db.session.delete(block)
    db.session.flush()


def list_blocked_users(user_id):
    return (
        User.query.join(BlockedUser, BlockedUser.blocked_id == User.id)
        .filter(BlockedUser.blocker_id == user_id)
        .order_by(BlockedUser.id.desc())
        .all()
    )


def is_blocked_either_way(user_a, user_b):
    return (
        BlockedUser.query.filter(
            or_(
                (BlockedUser.blocker_id == user_a) & (BlockedUser.blocked_id == user_b),
                (BlockedUser.blocker_id == user_b) & (BlockedUser.blocked_id == user_a),
            )
        ).first()
        is not None
    )


def blocked_user_ids_for(user_id):
    """Ids of everyone this user blocked OR who blocked this user."""
    rows = BlockedUser.query.filter(
        or_(BlockedUser.blocker_id == user_id, BlockedUser.blocked_id == user_id)
    ).all()
    ids = set()
    for row in rows:
        ids.add(row.blocked_id if row.blocker_id == user_id else row.blocker_id)
    return ids

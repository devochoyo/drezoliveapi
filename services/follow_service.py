"""Follow and unfollow logic."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from repository import follow_repository, user_repository
from services import notification_service, profile_service
from services.api_service import ApiError


def _follow_state(follower_id, target_id):
    return {
        "is_following": follow_repository.get_follow(follower_id, target_id) is not None,
        "followers_count": follow_repository.count_followers(target_id),
    }


def follow_user(follower_id, target_id):
    if follower_id == target_id:
        raise ApiError("You cannot follow yourself.", 400)
    target = user_repository.get_user_by_id(target_id)
    if not target or not target.is_active:
        raise ApiError("User not found.", 404)
    if follow_repository.is_blocked_either_way(follower_id, target_id):
        raise ApiError("You cannot follow this user.", 403)

    if not follow_repository.get_follow(follower_id, target_id):
        try:
            follow_repository.add_follow(follower_id, target_id)
            follower = user_repository.get_user_by_id(follower_id)
            notification_service.create_notification(
                target_id, "new_follower", "New follower", f"{follower.full_name} started following you."
            )
            db.session.commit()
        except IntegrityError:
            db.session.rollback()  # double tap - the follow already exists
    return _follow_state(follower_id, target_id)


def unfollow_user(follower_id, target_id):
    follow = follow_repository.get_follow(follower_id, target_id)
    if follow:
        follow_repository.remove_follow(follow)
        db.session.commit()
    return _follow_state(follower_id, target_id)


def list_followers(owner_id, viewer_id, page, per_page):
    users = follow_repository.list_followers(owner_id, per_page, (page - 1) * per_page)
    return {"users": profile_service.user_rows(users, viewer_id), "page": page, "per_page": per_page}


def list_following(owner_id, viewer_id, page, per_page):
    users = follow_repository.list_following(owner_id, per_page, (page - 1) * per_page)
    return {"users": profile_service.user_rows(users, viewer_id), "page": page, "per_page": per_page}

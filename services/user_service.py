"""Finding users (Friends screen) and blocking."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from repository import follow_repository, user_repository
from services import profile_service
from services.api_service import ApiError


def list_users(viewer_id, search, page, per_page):
    excluded = follow_repository.blocked_user_ids_for(viewer_id)
    excluded.add(viewer_id)  # do not list yourself
    search = (search or "").strip()[:60]
    users = user_repository.search_users(search, excluded, per_page, (page - 1) * per_page)
    return {"users": profile_service.user_rows(users, viewer_id), "page": page, "per_page": per_page}


def block_user(blocker_id, target_id):
    if blocker_id == target_id:
        raise ApiError("You cannot block yourself.", 400)
    target = user_repository.get_user_by_id(target_id)
    if not target:
        raise ApiError("User not found.", 404)

    if not follow_repository.get_block(blocker_id, target_id):
        try:
            follow_repository.add_block(blocker_id, target_id)
            # Blocking also ends any follow relationship in both directions
            follow_repository.remove_follows_between(blocker_id, target_id)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()  # a double tap - already blocked
    return {"is_blocked": True}


def unblock_user(blocker_id, target_id):
    block = follow_repository.get_block(blocker_id, target_id)
    if block:
        follow_repository.remove_block(block)
        db.session.commit()
    return {"is_blocked": False}


def list_blocked_users(user_id):
    users = follow_repository.list_blocked_users(user_id)
    return {"users": [profile_service.user_brief(user) for user in users]}

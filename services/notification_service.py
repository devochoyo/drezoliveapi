"""Notification records."""
from extensions import db
from repository import notification_repository
from services import realtime_service
from services.api_service import ApiError


def create_notification(user_id, notif_type, title, body=None):
    """Adds a notification to the CURRENT database transaction.

    It does not commit - the calling service commits everything together.
    """
    notification = notification_repository.create_notification(user_id, notif_type, title, body)
    # Pushed to the user's phone over WebSocket once the request has succeeded
    realtime_service.queue_event("notification:new", notification.to_dict(), realtime_service.user_room(user_id))


def list_notifications(user_id, page, per_page):
    items = notification_repository.list_notifications(user_id, per_page, (page - 1) * per_page)
    return {
        "notifications": [item.to_dict() for item in items],
        "unread_count": notification_repository.unread_count(user_id),
        "page": page,
        "per_page": per_page,
    }


def mark_read(user_id, notification_id):
    notification = notification_repository.get_notification(notification_id)
    if not notification or notification.user_id != user_id:
        raise ApiError("Notification not found.", 404)
    notification_repository.mark_read(notification)
    db.session.commit()
    return notification.to_dict()


def mark_all_read(user_id):
    notification_repository.mark_all_read(user_id)
    db.session.commit()
    return {"unread_count": 0}

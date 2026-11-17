"""Database functions for notifications."""
from extensions import db
from model.model import Notification


def create_notification(user_id, notif_type, title, body=None):
    notification = Notification(user_id=user_id, notif_type=notif_type, title=title, body=body)
    db.session.add(notification)
    db.session.flush()
    return notification


def list_notifications(user_id, limit, offset):
    return (
        Notification.query.filter_by(user_id=user_id)
        .order_by(Notification.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def unread_count(user_id):
    return Notification.query.filter_by(user_id=user_id, is_read=False).count()


def get_notification(notification_id):
    return db.session.get(Notification, notification_id)


def mark_read(notification):
    notification.is_read = True
    db.session.flush()


def mark_all_read(user_id):
    Notification.query.filter_by(user_id=user_id, is_read=False).update(
        {"is_read": True}, synchronize_session=False
    )
    db.session.flush()

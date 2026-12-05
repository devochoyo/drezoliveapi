"""Database functions for live-stream records."""
from extensions import db
from model.model import LiveStream, utcnow

ACTIVE_STATUSES = ("created", "live")


def create_stream(host_id, title, room_id, max_participants):
    stream = LiveStream(
        host_id=host_id, title=title, room_id=room_id, max_participants=max_participants, status="created"
    )
    db.session.add(stream)
    db.session.flush()
    return stream


def get_stream(stream_id, lock=False):
    """lock=True locks the row until the transaction ends (prevents race conditions)."""
    query = LiveStream.query.filter_by(id=stream_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def get_active_stream_for_host(host_id):
    return LiveStream.query.filter(
        LiveStream.host_id == host_id, LiveStream.status.in_(ACTIVE_STATUSES)
    ).first()


def list_live_streams(excluded_host_ids, limit, offset):
    query = LiveStream.query.filter(LiveStream.status == "live")
    if excluded_host_ids:
        query = query.filter(~LiveStream.host_id.in_(list(excluded_host_ids)))
    return query.order_by(LiveStream.started_at.desc()).limit(limit).offset(offset).all()


def mark_live(stream):
    stream.status = "live"
    stream.started_at = utcnow()
    db.session.flush()


def mark_ended(stream):
    stream.status = "ended"
    stream.ended_at = utcnow()
    db.session.flush()


def increment_likes(stream):
    """Atomic +1 so simultaneous likes are never lost."""
    LiveStream.query.filter_by(id=stream.id).update(
        {"like_count": LiveStream.like_count + 1}, synchronize_session=False
    )
    db.session.flush()
    db.session.refresh(stream)
    return stream.like_count


def list_open_streams():
    """Every stream that has not ended (created or live)."""
    return LiveStream.query.filter(LiveStream.status.in_(ACTIVE_STATUSES)).all()


def touch_host(stream, when=None):
    """Remember that the host's app was heard from just now."""
    stream.host_last_seen = when or utcnow()
    db.session.flush()


def touch_all_open_hosts(when=None):
    """Used when the server starts: every open stream gets a fresh 'host seen' time, so a restart
    never makes a healthy stream look abandoned."""
    LiveStream.query.filter(LiveStream.status.in_(ACTIVE_STATUSES)).update(
        {"host_last_seen": when or utcnow()}, synchronize_session=False
    )
    db.session.flush()

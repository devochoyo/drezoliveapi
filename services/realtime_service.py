"""Real-time (WebSocket) helpers.

Two jobs:
  1. Remember who is connected (in memory, so this needs ONE worker process; see README).
  2. Let normal services say "send this event" with queue_event(). The events are held until
     the request finished successfully (after the database commit) and are then sent by
     flush_pending(). If the request fails, nothing is sent.

Rooms:
  user:<id>    private room of one user (chat messages, notifications, join-request answers)
  stream:<id>  everyone watching one live stream (comments, flowers, counts, stage changes)
"""
import logging
import threading
import time

from flask import g

from extensions import socketio

logger = logging.getLogger(__name__)

COMMENT_MIN_INTERVAL_SECONDS = 0.4  # at most ~2 comments per second per user

_lock = threading.Lock()
_sid_info = {}  # socket id -> {"user": user card, "streams": set of stream ids}
_user_sids = {}  # user id -> set of socket ids (a user can have several devices)
_last_comment_at = {}  # user id -> time of the last comment


def user_room(user_id):
    return f"user:{user_id}"


def stream_room(stream_id):
    return f"stream:{stream_id}"


# --- Who is connected ---------------------------------------------------------
def register(sid, user):
    with _lock:
        _sid_info[sid] = {"user": user, "streams": set()}
        _user_sids.setdefault(user["id"], set()).add(sid)


def unregister(sid):
    """Forget a closed connection. Returns (user_id, [stream ids it was in])."""
    with _lock:
        info = _sid_info.pop(sid, None)
        if info is None:
            return None, []
        user_id = info["user"]["id"]
        sids = _user_sids.get(user_id, set())
        sids.discard(sid)
        if not sids:
            _user_sids.pop(user_id, None)
            _last_comment_at.pop(user_id, None)
        return user_id, list(info["streams"])


def get_user(sid):
    with _lock:
        info = _sid_info.get(sid)
        return info["user"] if info else None


def is_online(user_id):
    with _lock:
        return bool(_user_sids.get(user_id))


def add_stream(sid, stream_id):
    with _lock:
        if sid in _sid_info:
            _sid_info[sid]["streams"].add(stream_id)


def remove_stream(sid, stream_id):
    with _lock:
        if sid in _sid_info:
            _sid_info[sid]["streams"].discard(stream_id)


def in_stream(sid, stream_id):
    with _lock:
        info = _sid_info.get(sid)
        return bool(info) and stream_id in info["streams"]


def user_has_stream_connection(user_id, stream_id):
    with _lock:
        return any(stream_id in _sid_info[sid]["streams"] for sid in _user_sids.get(user_id, ()) if sid in _sid_info)


def allow_comment(user_id):
    """Simple anti-spam: returns False if the user commented a moment ago."""
    now = time.monotonic()
    with _lock:
        last = _last_comment_at.get(user_id, 0)
        if now - last < COMMENT_MIN_INTERVAL_SECONDS:
            return False
        _last_comment_at[user_id] = now
        return True


# --- Queue now, send after the request succeeded ---------------------------------
def _pending():
    if "pending_realtime" not in g:
        g.pending_realtime = []
    return g.pending_realtime


def queue_event(event, data, room):
    _pending().append(("emit", event, data, room))


def queue_leave_room(user_id, stream_id):
    """Take all of this user's sockets out of the stream room."""
    _pending().append(("leave", user_id, stream_id))


def queue_close_room(stream_id):
    """Empty the stream room (used when the stream ends, after 'stream:ended' was sent)."""
    _pending().append(("close", stream_id))


def discard_pending():
    g.pop("pending_realtime", None)


def flush_pending():
    items = g.pop("pending_realtime", None) or []
    for item in items:
        try:
            if item[0] == "emit":
                socketio.emit(item[1], item[2], to=item[3])
            elif item[0] == "leave":
                _leave_stream_room(item[1], item[2])
            elif item[0] == "close":
                _close_stream_room(item[1])
        except Exception:
            logger.exception("Could not send a real-time event")


def _leave_stream_room(user_id, stream_id):
    with _lock:
        sids = [
            sid for sid in _user_sids.get(user_id, ()) if sid in _sid_info and stream_id in _sid_info[sid]["streams"]
        ]
    for sid in sids:
        socketio.server.leave_room(sid, stream_room(stream_id), namespace="/")
        remove_stream(sid, stream_id)


def _close_stream_room(stream_id):
    with _lock:
        for info in _sid_info.values():
            info["streams"].discard(stream_id)
    socketio.close_room(stream_room(stream_id))

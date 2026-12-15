"""Real-time (WebSocket) helpers.

Two jobs:
  1. Remember who is connected (in memory, so this needs ONE worker process; see README).
  2. Let normal services say "send this event" with queue_event(). The events are held until
     the request finished successfully (after the database commit) and are then sent by
     flush_pending(). If the request fails, nothing is sent.

Rooms:
  user:<id>    private room of one user (chat messages, notifications, join-request answers)
  stream:<id>  everyone watching one live stream (comments, flowers, counts, stage changes)
  feed         every connected app (tells the Home screen to reload when a live starts/ends or a post is made)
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


FEED_ROOM = "feed"


def queue_feed_changed(reason, **extra):
    """Tell every connected app that the Home feed changed (new live, live ended, new post)."""
    queue_event("feed:changed", dict(extra, reason=reason), FEED_ROOM)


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


# --- Host moderation: muted people (kept in memory like the rest of this file) ---------
# stream id -> {"all": bool, "muted": set of user ids, "allowed": set of user ids}
# "Muted" only ever means: a guest's microphone is switched off. Viewers are never muted.
_mute_state = {}


def _mute_entry(stream_id):
    return _mute_state.setdefault(stream_id, {"all": False, "muted": set(), "allowed": set()})


def mute_user(stream_id, user_id):
    with _lock:
        entry = _mute_entry(stream_id)
        entry["muted"].add(user_id)
        entry["allowed"].discard(user_id)


def unmute_user(stream_id, user_id):
    with _lock:
        entry = _mute_entry(stream_id)
        entry["muted"].discard(user_id)
        if entry["all"]:
            entry["allowed"].add(user_id)  # an exception to "everyone is muted"


def forget_user(stream_id, user_id):
    """A guest left the stage: drop their own mute, so a later approval follows "mute all" only."""
    with _lock:
        entry = _mute_state.get(stream_id)
        if entry:
            entry["muted"].discard(user_id)
            entry["allowed"].discard(user_id)


def mute_all(stream_id):
    with _lock:
        entry = _mute_entry(stream_id)
        entry["all"] = True
        entry["allowed"].clear()


def unmute_all(stream_id):
    with _lock:
        _mute_state.pop(stream_id, None)


def is_muted(stream_id, user_id):
    with _lock:
        entry = _mute_state.get(stream_id)
        if not entry:
            return False
        if user_id in entry["muted"]:
            return True
        return entry["all"] and user_id not in entry["allowed"]


def mute_snapshot(stream_id):
    """What the host's screen needs: {"all_muted": bool, "muted_user_ids": [...]}."""
    with _lock:
        entry = _mute_state.get(stream_id)
        if not entry:
            return {"all_muted": False, "muted_user_ids": []}
        return {"all_muted": entry["all"], "muted_user_ids": sorted(entry["muted"])}


def forget_stream(stream_id):
    with _lock:
        _mute_state.pop(stream_id, None)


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


def queue_disconnect_user(user_id):
    """Close every socket of this user (their account was suspended)."""
    _pending().append(("disconnect", user_id))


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
            elif item[0] == "disconnect":
                _disconnect_user(item[1])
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


def _disconnect_user(user_id):
    with _lock:
        sids = list(_user_sids.get(user_id, ()))
    for sid in sids:
        socketio.server.disconnect(sid, namespace="/")


def _close_stream_room(stream_id):
    with _lock:
        for info in _sid_info.values():
            info["streams"].discard(stream_id)
    socketio.close_room(stream_room(stream_id))

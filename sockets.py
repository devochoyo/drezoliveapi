"""WebSocket (Socket.IO) events. Like routes.py, this file only receives events, validates,
calls a service and answers; the logic lives in the services folder.

Connect:   io(url, auth: {"token": "<access token>"})      (or ?token=<access token>)
Client -> server events (each one is answered with an acknowledgement {success, message, data}):
    stream:join   {stream_id}            enter a live room (you must have called REST /join first)
    stream:leave  {stream_id}            leave the live room
    comment:send  {stream_id, text}      live comment (shown to everyone in the room)
    message:send  {receiver_id, body}    private chat message
    message:read  {conversation_id}      mark a chat as read
Server -> client events are listed in README.md (section 15).
"""
import functools
import logging
import time

import jwt as pyjwt

from flask import current_app, request
from flask_jwt_extended import decode_token
from flask_socketio import emit, join_room, leave_room
from socketio.exceptions import ConnectionRefusedError

from extensions import db, socketio
from model.model import iso, utcnow
from repository import user_repository
from services import live_stream_service, message_service, profile_service, realtime_service
from services.api_service import ApiError, to_positive_int

logger = logging.getLogger(__name__)

DISCONNECT_GRACE_SECONDS = 30  # time a dropped viewer/guest has to reconnect before they are marked as dropped
MAX_COMMENT_LENGTH = 200


def _ack_error(message, error_code=None):
    body = {"success": False, "message": message}
    if error_code:
        body["error_code"] = error_code
    return body


def _refuse(log_message, reason, *log_args):
    """Logs the real reason on the server console and refuses the connection.
    Only a short code goes to the app; the details stay in the server log."""
    logger.warning("Socket rejected: " + log_message + " [%s]", *log_args, reason)
    raise ConnectionRefusedError(reason.split(":", 1)[0].strip())


def _describe_token(token):
    """Debug info for the console: when the token was issued/expires compared with the server clock (no secrets)."""
    try:
        claims = pyjwt.decode(token, options={"verify_signature": False})
        now = int(time.time())
        exp, iat = claims.get("exp"), claims.get("iat")
        return "user=%s type=%s age=%ss expired_by=%ss" % (
            claims.get("sub"), claims.get("type"),
            now - iat if isinstance(iat, (int, float)) else "?",
            now - exp if isinstance(exp, (int, float)) else "?",
        )
    except Exception as error:
        return "unreadable token (%s)" % type(error).__name__


def _authenticate(auth):
    """Returns the user card for a valid access token. Otherwise refuses the connection
    with a clear reason (logged on the server and sent to the app)."""
    token = auth.get("token") if isinstance(auth, dict) else None
    token = token or request.args.get("token")
    if not token or not isinstance(token, str):
        _refuse("no token received (auth type: %s)", "token_missing: no access token was sent", type(auth).__name__)
    if token.lower().startswith("bearer "):
        token = token[7:]
    try:
        claims = decode_token(token)
    except Exception as error:  # expired, tampered, malformed...
        logger.warning("Socket token details: %s", _describe_token(token))
        _refuse("token invalid/expired (%s: %s)", "token_invalid: token is expired or invalid", type(error).__name__, error)
    if claims.get("type") != "access":
        _refuse("token type is %r, not 'access'", "wrong_token_type: an access token is required", claims.get("type"))
    try:
        user = user_repository.get_user_by_id(int(claims["sub"]))
    except Exception:
        logger.exception("Socket rejected: database error while loading the user")
        db.session.rollback()
        raise ConnectionRefusedError("server_error")
    if not user:
        _refuse("user %s not found", "user_not_found: this account no longer exists", claims.get("sub"))
    if not user.is_active:
        _refuse("user %s is deactivated", "account_disabled: this account has been disabled", user.id)
    return profile_service.user_brief(user)


def _event(func):
    """Common wrapper: must be logged in, validate data, flush events, turn errors into an acknowledgement."""

    @functools.wraps(func)
    def wrapper(data=None, *extra):
        user = realtime_service.get_user(request.sid)
        if user is None:
            return _ack_error("Not authenticated.", "unauthenticated")
        try:
            if not isinstance(data, dict):
                raise ApiError("Event data must be a JSON object.", 400)
            result = func(user, data)
            realtime_service.flush_pending()
            return {"success": True, "message": "OK", "data": result or {}}
        except ApiError as error:
            db.session.rollback()
            realtime_service.discard_pending()
            return _ack_error(error.message, error.error_code)
        except Exception:
            logger.exception("WebSocket event failed")
            db.session.rollback()
            realtime_service.discard_pending()
            return _ack_error("Something went wrong. Please try again.", "server_error")

    return wrapper


# --- Connection ---------------------------------------------------------------
@socketio.on("connect")
def on_connect(auth=None):
    user = _authenticate(auth)  # refuses the connection (with a reason) when the login is not valid
    realtime_service.register(request.sid, user)
    join_room(realtime_service.user_room(user["id"]))
    join_room(realtime_service.FEED_ROOM)  # Home feed updates (new live / new post)
    try:
        # Messages that arrived while this user was offline are now 'delivered'
        message_service.deliver_pending(user["id"])
        realtime_service.flush_pending()
    except Exception:
        logger.exception("Could not mark waiting messages as delivered")
        db.session.rollback()
        realtime_service.discard_pending()
    emit("connected", {"user_id": user["id"]})


@socketio.on("disconnect")
def on_disconnect(*args):
    user_id, stream_ids = realtime_service.unregister(request.sid)
    if user_id is None:
        return
    app = current_app._get_current_object()
    for stream_id in stream_ids:
        socketio.start_background_task(_leave_after_grace, app, user_id, stream_id)


def _leave_after_grace(app, user_id, stream_id):
    """Wait a little: a phone that briefly lost signal should not drop off the stage."""
    socketio.sleep(DISCONNECT_GRACE_SECONDS)
    if realtime_service.user_has_stream_connection(user_id, stream_id):
        return  # they reconnected
    with app.app_context():
        try:
            live_stream_service.handle_disconnect(user_id, stream_id)
            realtime_service.flush_pending()
        except Exception:
            logger.exception("Disconnect clean-up failed")
            db.session.rollback()


# --- Live room ---------------------------------------------------------------
@socketio.on("stream:join")
@_event
def on_stream_join(user, data):
    stream_id = to_positive_int(data.get("stream_id"), "stream_id")
    result = live_stream_service.verify_stream_member(stream_id, user["id"])
    join_room(realtime_service.stream_room(stream_id))
    realtime_service.add_stream(request.sid, stream_id)
    return result


@socketio.on("stream:leave")
@_event
def on_stream_leave(user, data):
    stream_id = to_positive_int(data.get("stream_id"), "stream_id")
    leave_room(realtime_service.stream_room(stream_id))
    realtime_service.remove_stream(request.sid, stream_id)
    return {}


@socketio.on("comment:send")
@_event
def on_comment_send(user, data):
    stream_id = to_positive_int(data.get("stream_id"), "stream_id")
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ApiError("Comment cannot be empty.", 400)
    text = text.strip()
    if len(text) > MAX_COMMENT_LENGTH:
        raise ApiError(f"Comment is too long (max {MAX_COMMENT_LENGTH} characters).", 400)
    if not realtime_service.in_stream(request.sid, stream_id):
        raise ApiError("Enter the live room first (stream:join).", 403, "not_in_stream")
    if not realtime_service.allow_comment(user["id"]):
        raise ApiError("You are sending comments too fast.", 429, "rate_limited")

    comment = {"stream_id": stream_id, "user": user, "text": text, "created_at": iso(utcnow())}
    realtime_service.queue_event("comment:new", comment, realtime_service.stream_room(stream_id))
    return {}


# --- Private chat --------------------------------------------------------------
@socketio.on("message:send")
@_event
def on_message_send(user, data):
    receiver_id = to_positive_int(data.get("receiver_id"), "receiver_id")
    return message_service.send_message(user["id"], receiver_id, data.get("body"))


@socketio.on("message:read")
@_event
def on_message_read(user, data):
    conversation_id = to_positive_int(data.get("conversation_id"), "conversation_id")
    return message_service.mark_conversation_read(user["id"], conversation_id)


# --- Streams whose host is gone ------------------------------------------------
HOST_CHECK_INTERVAL_SECONDS = 30


def _host_is_present(host_id, stream_id):
    """The host counts as present while a phone of theirs is inside the stream's live room."""
    return realtime_service.user_has_stream_connection(host_id, stream_id)


def _watch_hosts(app):
    """Every 30 seconds: end any stream whose host has not been in it for 5 minutes."""
    while True:
        socketio.sleep(HOST_CHECK_INTERVAL_SECONDS)
        try:
            with app.app_context():
                live_stream_service.end_streams_without_host(_host_is_present, time.monotonic())
                realtime_service.flush_pending()
        except Exception:
            logger.exception("Host check failed")
            try:
                db.session.rollback()
            except Exception:
                pass


def start_host_watchdog(app):
    """Starts the background check once (one worker process only, see README)."""
    if getattr(start_host_watchdog, "_started", False):
        return
    start_host_watchdog._started = True
    try:
        with app.app_context():
            live_stream_service.mark_hosts_present_after_boot()
    except Exception:
        logger.exception("Could not reset the host presence times at start-up")
        try:
            db.session.rollback()
        except Exception:
            pass
    socketio.start_background_task(_watch_hosts, app)

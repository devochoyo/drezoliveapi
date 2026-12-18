"""Live-stream business logic: sessions, joining, guest requests and moderation.

VideoSDK itself is only called through videosdk_service.py.
Rules: the host starts/ends the stream and manages guests. Viewers join, like,
and may ask to join as guests. Stage = host + guests, limited by max_participants.
"""
import logging
import os

from sqlalchemy.exc import IntegrityError

from extensions import db
from model.model import iso, utcnow
from repository import follow_repository, gift_repository, live_stream_repository, participant_repository
from services import (
    notification_service,
    overlay_service,
    profile_service,
    realtime_service,
    user_service,
    videosdk_service,
    wallet_service,
)
from services.api_service import ApiError, format_count
from services.videosdk_service import VideoSdkError

logger = logging.getLogger(__name__)

HOST_SEEN_WRITE_INTERVAL_SECONDS = 5  # the host's "last seen" time is written to the database at most this often
GUEST_RESTORE_SECONDS = 120  # a guest whose connection dropped keeps the stage spot for this long
INVITE_LIFETIME_SECONDS = 60  # an invitation that is not answered in this time expires


# --- Small helpers ----------------------------------------------------------
def _overlay_dict(stream):
    return {"text": stream.overlay_text or "", "x": stream.overlay_x, "y": stream.overlay_y}


def _stream_dict(stream, viewer_count, is_following=None):
    host = profile_service.user_brief(stream.host)
    if is_following is not None:
        host["is_following"] = is_following
    return {
        "id": stream.id,
        "title": stream.title,
        "status": stream.status,
        "like_count": stream.like_count,
        "viewer_count": viewer_count,
        "viewer_count_display": format_count(viewer_count),
        "max_participants": stream.max_participants,
        "started_at": iso(stream.started_at),
        "host": host,
        "overlay": _overlay_dict(stream),
    }


def _get_stream_or_404(stream_id, lock=False):
    stream = live_stream_repository.get_stream(stream_id, lock=lock)
    if not stream:
        raise ApiError("Live stream not found.", 404)
    return stream


def _require_host(stream, user_id):
    if stream.host_id != user_id:
        raise ApiError("Only the host can do this.", 403, "not_host")


def _require_live(stream):
    if stream.status != "live":
        raise ApiError("This live stream is not live.", 409, "stream_not_live")


def _check_not_blocked(stream, user_id):
    if follow_repository.is_blocked_either_way(stream.host_id, user_id):
        raise ApiError("This live stream is not available.", 403, "blocked")


def _client_token(stream, user_id, is_host):
    try:
        return videosdk_service.generate_client_token(stream.room_id, user_id, is_host)
    except VideoSdkError as error:
        logger.error("_client_token: could not create a VideoSDK token: %s", error)
        raise ApiError("The live-streaming service is unavailable.", 502, "videosdk_error")


def _session_dict(stream, user_id, role):
    """Everything the app needs to join the VideoSDK room."""
    return {
        "stream": _stream_dict(stream, participant_repository.count_audience(stream.id)),
        "role": role,
        "room_id": stream.room_id,
        "participant_id": str(user_id),  # the id the app must use as VideoSDK participantId
        "token": _client_token(stream, user_id, role == "host"),
        "muted": role == "guest" and realtime_service.is_muted(stream.id, user_id),  # a guest muted by the host
    }


def _participants_payload(stream_id):
    stream = live_stream_repository.get_stream(stream_id)
    diamonds = gift_repository.diamonds_by_recipient(stream)  # shown on each person's video tile
    return [
        dict(
            profile_service.user_brief(p.user),
            role=p.role,
            muted=p.role == "guest" and realtime_service.is_muted(stream_id, p.user_id),
            diamonds=diamonds.get(p.user_id, 0),
        )
        for p in participant_repository.list_stage_participants(stream_id)
    ]


def _queue_viewer_count(stream_id):
    count = participant_repository.count_audience(stream_id)
    realtime_service.queue_event(
        "stream:viewer_count",
        {"stream_id": stream_id, "viewer_count": count, "viewer_count_display": format_count(count)},
        realtime_service.stream_room(stream_id),
    )


def _featured_user_id(stream):
    """The guest the host moved into the big picture, or None (the host is in it)."""
    if not stream.featured_user_id:
        return None
    participant = participant_repository.get_participant(stream.id, stream.featured_user_id)
    if participant and participant.status == "active" and participant.role == "guest":
        return stream.featured_user_id
    return None


def _queue_participants(stream_id):
    stream = live_stream_repository.get_stream(stream_id)
    realtime_service.queue_event(
        "stream:participants",
        {
            "stream_id": stream_id,
            "participants": _participants_payload(stream_id),
            "featured_user_id": _featured_user_id(stream),
        },
        realtime_service.stream_room(stream_id),
    )


def _deactivate_room_quietly(room_id):
    try:
        videosdk_service.deactivate_room(room_id)
    except VideoSdkError:
        logger.warning("Could not deactivate VideoSDK room %s", room_id)


def _request_dict(join_request):
    return {
        "id": join_request.id,
        "stream_id": join_request.stream_id,
        "status": join_request.status,
        "created_at": iso(join_request.created_at),
        "user": profile_service.user_brief(join_request.user),
    }


def _get_or_create_participant(stream_id, user_id):
    participant = participant_repository.get_participant(stream_id, user_id)
    if participant:
        return participant
    try:
        return participant_repository.create_participant(stream_id, user_id, "viewer")
    except IntegrityError:
        db.session.rollback()  # two joins at the same moment - use the one that won
        return participant_repository.get_participant(stream_id, user_id)


def _touch_host(stream):
    """The host's app was heard from: remember it (written to the database at most every few seconds)."""
    last = stream.host_last_seen
    if last is None or (utcnow() - last).total_seconds() >= HOST_SEEN_WRITE_INTERVAL_SECONDS:
        live_stream_repository.touch_host(stream)


def _restore_member(stream, participant):
    """Puts a person whose connection dropped back on the stream and returns their role.
    A guest keeps the stage spot when they come back soon enough and there is still room."""
    role = "viewer"
    if (
        participant.role == "guest"
        and participant.left_at is not None
        and (utcnow() - participant.left_at).total_seconds() <= GUEST_RESTORE_SECONDS
        and participant_repository.count_active_by_roles(stream.id, ["host", "guest"]) < stream.max_participants
    ):
        role = "guest"
    participant_repository.restore_participant(participant, role)
    return role


def restore_dropped_member(stream, user_id):
    """A viewer or guest whose socket dropped for a moment, but whose app is still on the live screen,
    is put back as soon as the app talks to the server again (the caller commits).
    Returns the participant row (or None)."""
    participant = participant_repository.get_participant(stream.id, user_id)
    if not participant or participant.status != "dropped" or stream.status != "live" or user_id == stream.host_id:
        return participant
    if follow_repository.is_blocked_either_way(stream.host_id, user_id):
        return participant
    role = _restore_member(stream, participant)
    _queue_viewer_count(stream.id)
    if role == "guest":
        _queue_participants(stream.id)
    return participant


def require_active_member(stream, user_id, message="Join the live stream first."):
    """The person's active participant row. Someone who was only dropped by a connection problem is restored first."""
    participant = restore_dropped_member(stream, user_id)
    if not participant or participant.status != "active":
        raise ApiError(message, 403, "not_in_stream")
    return participant


# --- Host: create / start / end --------------------------------------------
def create_stream(host_id, title):
    title = str(title or "").strip()[:150] or "Live stream"
    if live_stream_repository.get_active_stream_for_host(host_id):
        raise ApiError("You already have an active live stream.", 409, "stream_already_active")

    try:
        room_id = videosdk_service.create_room()
    except VideoSdkError as error:
        logger.error("create_stream: VideoSDK create_room failed for host %s: %s", host_id, error)
        raise ApiError("Could not create the live-stream room. Please try again.", 502, "videosdk_error")

    try:
        stream = live_stream_repository.create_stream(
            host_id, title, room_id, wallet_service.get_setting_int("max_participants")
        )
        participant_repository.create_participant(stream.id, host_id, "host")
        live_stream_repository.touch_host(stream)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        _deactivate_room_quietly(room_id)
        raise ApiError("You already have an active live stream.", 409, "stream_already_active")
    return _session_dict(stream, host_id, "host")


def start_stream(stream_id, host_id):
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    if stream.status == "ended":
        raise ApiError("This live stream has already ended.", 409, "stream_ended")
    _touch_host(stream)
    if stream.status == "created":
        live_stream_repository.mark_live(stream)
        realtime_service.queue_feed_changed("live_started", stream_id=stream.id, host_id=stream.host_id)
    db.session.commit()
    return {"stream": _stream_dict(stream, participant_repository.count_audience(stream.id))}


def _finish_stream(stream):
    """Ends a stream (used when the host ends it, and by the automatic clean-up)."""
    if stream.status == "ended":
        return
    live_stream_repository.mark_ended(stream)
    participant_repository.deactivate_all(stream.id)
    participant_repository.cancel_pending_requests(stream.id)
    participant_repository.cancel_pending_invites(stream.id)
    db.session.commit()
    # Everyone in the live room, and the host's own phone, is told at once so the screen closes immediately.
    realtime_service.queue_event("stream:ended", {"stream_id": stream.id}, realtime_service.stream_room(stream.id))
    realtime_service.queue_event("stream:ended", {"stream_id": stream.id}, realtime_service.user_room(stream.host_id))
    realtime_service.queue_feed_changed("live_ended", stream_id=stream.id, host_id=stream.host_id)
    realtime_service.queue_close_room(stream.id)
    realtime_service.forget_stream(stream.id)
    _deactivate_room_quietly(stream.room_id)


def end_stream(stream_id, host_id):
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    _finish_stream(stream)
    return {"stream": _stream_dict(stream, 0)}


def update_overlay(stream_id, host_id, data):
    """Host only: the text box shown on top of the video. Send text (empty removes it) and/or x, y."""
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    if stream.status == "ended":
        raise ApiError("This live stream has already ended.", 409, "stream_ended")
    if "text" in data:
        stream.overlay_text = overlay_service.clean_text(data["text"]) or None
    for axis in ("x", "y"):
        if axis in data:
            value = data[axis]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ApiError(f"{axis} must be a number from 0 to 1.", 400)
            setattr(stream, f"overlay_{axis}", float(value))
    _touch_host(stream)
    overlay = _overlay_dict(stream)
    realtime_service.queue_event(
        "stream:overlay", dict(overlay, stream_id=stream.id), realtime_service.stream_room(stream.id)
    )
    db.session.commit()
    return {"overlay": overlay}


def remove_from_all_lives(user_id):
    """Used when an account is suspended: end their own live and take them out of anyone else's."""
    own = live_stream_repository.get_active_stream_for_host(user_id)
    if own:
        _finish_stream(own)
    for participant in participant_repository.list_active_for_user(user_id):
        if participant.stream.host_id != user_id:
            leave_stream(participant.stream_id, user_id)


def get_my_active_stream(host_id):
    """The host's own stream that is still open (so the app can offer to rejoin it)."""
    stream = live_stream_repository.get_active_stream_for_host(host_id)
    if not stream:
        return {"stream": None}
    # The host app asks this every few seconds while it is on its live screen, so it doubles as a heartbeat.
    _touch_host(stream)
    db.session.commit()
    return {"stream": _stream_dict(stream, participant_repository.count_audience(stream.id))}


def list_viewers(stream_id, host_id):
    """Host only: the people watching right now."""
    stream = _get_stream_or_404(stream_id)
    _require_host(stream, host_id)
    rows = participant_repository.list_audience(stream.id)
    invited = participant_repository.pending_invite_user_ids(stream.id)
    return {
        "viewers": [
            dict(profile_service.user_brief(p.user), role=p.role, invited=p.user_id in invited) for p in rows
        ]
    }


# --- Automatic end when the host is gone --------------------------------------
def _absent_limit():
    try:
        return max(60, int(os.environ.get("HOST_ABSENT_LIMIT_SECONDS", 5 * 60)))
    except ValueError:
        return 5 * 60


HOST_ABSENT_LIMIT_SECONDS = _absent_limit()  # a stream without its host this long is ended
_host_absent_since = {}  # stream id -> time (monotonic) when the host was first seen missing


def _host_seen_recently(stream):
    """True while the host's app talked to the server (heartbeat / polling) within the limit."""
    last = stream.host_last_seen
    return last is not None and (utcnow() - last).total_seconds() < HOST_ABSENT_LIMIT_SECONDS


def mark_hosts_present_after_boot():
    """Called once when the server starts: a restart must never make a healthy stream look abandoned."""
    live_stream_repository.touch_all_open_hosts()
    db.session.commit()


def end_streams_without_host(host_is_present, now):
    """Called every ~30 seconds. host_is_present(host_id, stream_id) says whether the host
    is connected to the live room. A stream is only ended when BOTH signals agree that the host
    is gone for HOST_ABSENT_LIMIT_SECONDS: the host is not in the live room AND the host's app
    has not talked to the server (heartbeat, polling, any live request) in that time.
    Returns the number of streams ended."""
    ended = 0
    open_streams = live_stream_repository.list_open_streams()
    open_ids = {stream.id for stream in open_streams}
    for stream_id in list(_host_absent_since):
        if stream_id not in open_ids:
            _host_absent_since.pop(stream_id, None)

    for stream in open_streams:
        if host_is_present(stream.host_id, stream.id):
            _host_absent_since.pop(stream.id, None)
            continue
        since = _host_absent_since.setdefault(stream.id, now)
        if now - since < HOST_ABSENT_LIMIT_SECONDS:
            continue
        if _host_seen_recently(stream):
            continue  # not in the room (socket problem), but the app is alive and talking to the server
        locked = _get_stream_or_404(stream.id, lock=True)
        if locked.status == "ended" or _host_seen_recently(locked):
            continue
        _finish_stream(locked)
        _host_absent_since.pop(stream.id, None)
        logger.info("Stream %s ended automatically: the host was away for %s seconds.", stream.id, HOST_ABSENT_LIMIT_SECONDS)
        ended += 1
    return ended


# --- Everyone: browse streams -----------------------------------------------
def list_active_streams(user_id, page, per_page):
    excluded = follow_repository.blocked_user_ids_for(user_id)  # blocked hosts never appear
    excluded.add(user_id)  # your own stream is not shown on your Home feed
    streams = live_stream_repository.list_live_streams(excluded, per_page, (page - 1) * per_page)
    counts = participant_repository.audience_count_map([stream.id for stream in streams])
    followed = follow_repository.following_set(user_id, [stream.host_id for stream in streams])
    return {
        "streams": [_stream_dict(s, counts.get(s.id, 0), s.host_id in followed) for s in streams],
        "page": page,
        "per_page": per_page,
    }


def get_stream_details(stream_id, user_id):
    stream = _get_stream_or_404(stream_id)
    _check_not_blocked(stream, user_id)
    is_following = follow_repository.get_follow(user_id, stream.host_id) is not None
    # The apps ask for the details every few seconds while the person is on the screen. That also keeps
    # the host marked as present and puts back a viewer whose socket dropped for a moment.
    if user_id == stream.host_id:
        if stream.status != "ended":
            _touch_host(stream)
    else:
        restore_dropped_member(stream, user_id)
    db.session.commit()
    data = _stream_dict(stream, participant_repository.count_audience(stream.id), is_following)
    data["participants"] = _participants_payload(stream.id)
    data["featured_user_id"] = _featured_user_id(stream)
    return data


# --- Viewers and guests -----------------------------------------------------
def join_stream(stream_id, user_id):
    stream = _get_stream_or_404(stream_id)

    if user_id == stream.host_id:
        if stream.status == "ended":
            raise ApiError("This live stream has already ended.", 409, "stream_ended")
        participant = participant_repository.get_participant(stream.id, user_id)
        if participant.status != "active":
            participant_repository.activate_participant(participant, "host")
        _touch_host(stream)
        role = "host"
    else:
        _check_not_blocked(stream, user_id)
        _require_live(stream)
        participant = _get_or_create_participant(stream.id, user_id)
        if participant.status == "dropped":
            # The connection was lost for a moment: a guest gets the stage spot back when it is still free
            if _restore_member(stream, participant) == "guest":
                _queue_participants(stream.id)
        elif participant.status != "active":
            # Someone who left or was removed comes back as a normal viewer
            participant_repository.activate_participant(participant, "viewer")
        role = participant.role
    if role != "host":
        _queue_viewer_count(stream.id)
    db.session.commit()
    return _session_dict(stream, user_id, role)


def leave_stream(stream_id, user_id):
    stream = _get_stream_or_404(stream_id)
    if user_id == stream.host_id:
        raise ApiError("The host must end the live stream instead of leaving it.", 400, "host_cannot_leave")
    participant = participant_repository.get_participant(stream.id, user_id)
    if participant and participant.status == "active":
        was_guest = participant.role == "guest"
        participant_repository.deactivate_participant(participant, "left")
        participant_repository.cancel_pending_requests(stream.id, user_id)
        participant_repository.cancel_pending_invites(stream.id, user_id)
        _queue_viewer_count(stream.id)
        if was_guest:
            realtime_service.forget_user(stream.id, user_id)  # a muted guest who leaves is no longer muted
            _queue_participants(stream.id)
        realtime_service.queue_leave_room(user_id, stream.id)
        db.session.commit()
    return {}


def like_stream(stream_id, user_id):
    stream = _get_stream_or_404(stream_id)
    _check_not_blocked(stream, user_id)
    _require_live(stream)
    require_active_member(stream, user_id)
    like_count = live_stream_repository.increment_likes(stream)
    realtime_service.queue_event(
        "stream:like_count", {"stream_id": stream.id, "like_count": like_count}, realtime_service.stream_room(stream.id)
    )
    db.session.commit()
    return {"like_count": like_count}


def request_to_join(stream_id, user_id):
    stream = _get_stream_or_404(stream_id)
    _check_not_blocked(stream, user_id)
    _require_live(stream)
    if user_id == stream.host_id:
        raise ApiError("You are the host of this live stream.", 400)

    participant = require_active_member(stream, user_id)
    if participant.role == "guest":
        raise ApiError("You are already a guest in this live stream.", 409, "already_guest")
    if participant_repository.get_pending_request(stream.id, user_id):
        raise ApiError("You already have a pending request.", 409, "request_pending")
    if _live_pending_invite(stream, user_id):
        raise ApiError("The host already invited you. Accept the invitation to go on stage.", 409, "invite_pending")
    if participant_repository.count_active_by_roles(stream.id, ["host", "guest"]) >= stream.max_participants:
        raise ApiError("The live stream is full.", 409, "stream_full")

    try:
        join_request = participant_repository.create_join_request(stream.id, user_id)
        requester = join_request.user
        notification_service.create_notification(
            stream.host_id, "join_request", "New join request", f"{requester.username} wants to join your live stream."
        )
        realtime_service.queue_event(
            "join_request:new",
            {"stream_id": stream.id, "request": _request_dict(join_request)},
            realtime_service.user_room(stream.host_id),
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("You already have a pending request.", 409, "request_pending")
    return {"request": _request_dict(join_request)}


# --- Host: manage guests ----------------------------------------------------
def list_pending_requests(stream_id, host_id):
    stream = _get_stream_or_404(stream_id)
    _require_host(stream, host_id)
    requests_ = participant_repository.list_pending_requests(stream.id)
    return {"requests": [_request_dict(item) for item in requests_]}


def _get_pending_request_or_error(stream, request_id):
    join_request = participant_repository.get_join_request(request_id)
    if not join_request or join_request.stream_id != stream.id:
        raise ApiError("Join request not found.", 404)
    if join_request.status != "pending":
        raise ApiError("This request has already been handled.", 409, "request_not_pending")
    return join_request


def approve_request(stream_id, request_id, host_id):
    stream = _get_stream_or_404(stream_id, lock=True)  # lock so two approvals cannot overfill the stage
    _require_host(stream, host_id)
    _require_live(stream)
    join_request = _get_pending_request_or_error(stream, request_id)

    participant = participant_repository.get_participant(stream.id, join_request.user_id)
    if not participant or participant.status != "active":
        participant_repository.set_request_status(join_request, "cancelled")
        db.session.commit()
        raise ApiError("This person has left the live stream.", 409, "requester_left")
    if participant_repository.count_active_by_roles(stream.id, ["host", "guest"]) >= stream.max_participants:
        raise ApiError("The live stream is full.", 409, "stream_full")

    participant_repository.activate_participant(participant, "guest")
    participant_repository.set_request_status(join_request, "approved")
    participant_repository.cancel_pending_invites(stream.id, join_request.user_id)
    notification_service.create_notification(
        join_request.user_id, "join_request_approved", "Request approved", "The host approved your request to join."
    )
    realtime_service.queue_event(
        "join_request:update",
        {"stream_id": stream.id, "request_id": join_request.id, "status": "approved"},
        realtime_service.user_room(join_request.user_id),
    )
    _queue_participants(stream.id)
    db.session.commit()
    return {"request": _request_dict(join_request), "guest": dict(profile_service.user_brief(participant.user), role="guest")}


def reject_request(stream_id, request_id, host_id):
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    join_request = _get_pending_request_or_error(stream, request_id)
    participant_repository.set_request_status(join_request, "rejected")
    notification_service.create_notification(
        join_request.user_id, "join_request_rejected", "Request declined", "The host declined your request to join."
    )
    realtime_service.queue_event(
        "join_request:update",
        {"stream_id": stream.id, "request_id": join_request.id, "status": "rejected"},
        realtime_service.user_room(join_request.user_id),
    )
    db.session.commit()
    return {"request": _request_dict(join_request)}


def remove_guest(stream_id, guest_id, host_id):
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    _require_live(stream)
    if guest_id == host_id:
        raise ApiError("You cannot remove yourself.", 400)

    participant = participant_repository.get_participant(stream.id, guest_id)
    if not participant or participant.status != "active" or participant.role != "guest":
        raise ApiError("This user is not a guest in your live stream.", 404)

    # The removed guest goes back to being a regular viewer who can rejoin and watch
    participant_repository.deactivate_participant(participant, status="removed", role="viewer")
    notification_service.create_notification(
        guest_id, "removed_from_stream", "Removed from stage", "The host removed you from the live stream."
    )
    realtime_service.queue_event("stream:removed", {"stream_id": stream.id}, realtime_service.user_room(guest_id))
    realtime_service.forget_user(stream.id, guest_id)
    _queue_participants(stream.id)
    _queue_mute_state(stream.id)
    db.session.commit()

    kicked = True
    try:
        videosdk_service.remove_participant(stream.room_id, guest_id)
    except VideoSdkError:
        kicked = False  # the guest is removed in our records; the app should also stop their video
    return {"removed_user_id": guest_id, "kicked": kicked}


def set_featured(stream_id, host_id, user_id):
    """Host only: swap a guest into the big picture (user_id), or put the host back (null)."""
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    _require_live(stream)
    if user_id is not None:
        if isinstance(user_id, bool) or not isinstance(user_id, int):
            raise ApiError("user_id must be a number or null.", 400)
        participant = participant_repository.get_participant(stream.id, user_id)
        if not participant or participant.status != "active" or participant.role != "guest":
            raise ApiError("This user is not a guest in your live stream.", 404)
    stream.featured_user_id = user_id
    _touch_host(stream)
    _queue_participants(stream.id)
    db.session.commit()
    return {"featured_user_id": user_id}


def block_from_live(stream_id, target_id, host_id):
    """Host only: total block of one person. They are taken out of this live now, and from then on the host
    and that person never see each other (lives, profiles, messages) - the same block as Settings > Blocked."""
    stream = _get_stream_or_404(stream_id)
    _require_host(stream, host_id)
    if target_id == host_id:
        raise ApiError("You cannot block yourself.", 400)
    user_service.block_user(host_id, target_id)  # also raises 404 for an unknown user

    stream = _get_stream_or_404(stream_id, lock=True)
    participant = participant_repository.get_participant(stream.id, target_id)
    kicked = False
    if participant and participant.status == "active":
        was_guest = participant.role == "guest"
        participant_repository.deactivate_participant(participant, status="removed", role="viewer")
        participant_repository.cancel_pending_requests(stream.id, target_id)
        participant_repository.cancel_pending_invites(stream.id, target_id)
        realtime_service.queue_event("stream:blocked", {"stream_id": stream.id}, realtime_service.user_room(target_id))
        realtime_service.forget_user(stream.id, target_id)
        _queue_viewer_count(stream.id)
        _queue_participants(stream.id)
        if was_guest:
            _queue_mute_state(stream.id)
        db.session.commit()
        try:
            videosdk_service.remove_participant(stream.room_id, target_id)
            kicked = True
        except VideoSdkError:
            pass  # the person is out in our records; their app also leaves when it gets stream:blocked
    return {"blocked_user_id": target_id, "kicked": kicked}


# --- Host: invite a viewer to the stage ------------------------------------------
# The host picks a viewer (viewers list, comment profile card). The viewer gets a pop-up with Accept / Reject.
# Accept puts them on the stage at once; Reject tells the host on the live screen.
def _invite_age_seconds(invite):
    return (utcnow() - invite.created_at).total_seconds()


def _live_pending_invite(stream, user_id):
    """The person's unanswered, not expired invitation (an expired one is closed on the spot)."""
    invite = participant_repository.get_pending_invite(stream.id, user_id)
    if invite and _invite_age_seconds(invite) > INVITE_LIFETIME_SECONDS:
        participant_repository.set_invite_status(invite, "cancelled")
        return None
    return invite


def _invite_dict(invite, stream=None):
    stream = stream or invite.stream
    return {
        "id": invite.id,
        "stream_id": invite.stream_id,
        "status": invite.status,
        "created_at": iso(invite.created_at),
        "expires_in": max(0, int(INVITE_LIFETIME_SECONDS - _invite_age_seconds(invite))),
        "title": stream.title,
        "host": profile_service.user_brief(stream.host),
        "user": profile_service.user_brief(invite.user),
    }


def _get_invite_for_user_or_404(stream, invite_id, user_id):
    invite = participant_repository.get_invite(invite_id)
    if not invite or invite.stream_id != stream.id or invite.user_id != user_id:
        raise ApiError("Invitation not found.", 404)
    return invite


def _queue_invite_update(stream, invite, status):
    """Both the host's screen and the invited person's other screens learn how the invitation ended."""
    payload = {
        "stream_id": stream.id,
        "invite_id": invite.id,
        "status": status,
        "user": profile_service.user_brief(invite.user),
    }
    realtime_service.queue_event("invite:update", payload, realtime_service.user_room(stream.host_id))
    realtime_service.queue_event("invite:update", payload, realtime_service.user_room(invite.user_id))


def invite_viewer(stream_id, target_id, host_id):
    """Host only: ask one viewer to join the stage."""
    stream = _get_stream_or_404(stream_id, lock=True)
    _require_host(stream, host_id)
    _require_live(stream)
    if target_id == host_id:
        raise ApiError("You cannot invite yourself.", 400)
    if follow_repository.is_blocked_either_way(host_id, target_id):
        raise ApiError("You cannot invite this user.", 403, "blocked")

    participant = participant_repository.get_participant(stream.id, target_id)
    if not participant or participant.status != "active":
        raise ApiError("This person is not watching your live stream right now.", 404, "not_in_stream")
    if participant.role == "guest":
        raise ApiError("This person is already on your stage.", 409, "already_guest")
    if participant_repository.count_active_by_roles(stream.id, ["host", "guest"]) >= stream.max_participants:
        raise ApiError("The live stream is full.", 409, "stream_full")
    if participant_repository.get_pending_request(stream.id, target_id):
        raise ApiError("This person already asked to join. Approve their request instead.", 409, "request_pending")
    if _live_pending_invite(stream, target_id):
        raise ApiError("You already invited this person.", 409, "invite_pending")

    try:
        invite = participant_repository.create_invite(stream.id, target_id)
        host = stream.host
        notification_service.create_notification(
            target_id, "live_invite", "Live invitation", f"{host.username} invited you to join their live stream."
        )
        realtime_service.queue_event(
            "invite:new",
            {"stream_id": stream.id, "invite": _invite_dict(invite, stream)},
            realtime_service.user_room(target_id),
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("You already invited this person.", 409, "invite_pending")
    return {"invite": _invite_dict(invite, stream)}


def accept_invite(stream_id, invite_id, user_id):
    """The invited viewer accepts: they are on the stage immediately."""
    stream = _get_stream_or_404(stream_id, lock=True)  # lock so two acceptances cannot overfill the stage
    _require_live(stream)
    invite = _get_invite_for_user_or_404(stream, invite_id, user_id)
    if invite.status != "pending":
        raise ApiError("This invitation is no longer available.", 409, "invite_not_pending")
    if _invite_age_seconds(invite) > INVITE_LIFETIME_SECONDS:
        participant_repository.set_invite_status(invite, "cancelled")
        db.session.commit()
        raise ApiError("This invitation has expired.", 409, "invite_expired")

    participant = require_active_member(stream, user_id)
    if participant.role != "guest":
        if participant_repository.count_active_by_roles(stream.id, ["host", "guest"]) >= stream.max_participants:
            raise ApiError("The live stream is full.", 409, "stream_full")
        participant_repository.activate_participant(participant, "guest")
        participant_repository.cancel_pending_requests(stream.id, user_id)
        _queue_participants(stream.id)
    participant_repository.set_invite_status(invite, "accepted")
    _queue_invite_update(stream, invite, "accepted")
    db.session.commit()
    return {"invite": _invite_dict(invite, stream), "guest": dict(profile_service.user_brief(participant.user), role="guest")}


def reject_invite(stream_id, invite_id, user_id):
    """The invited viewer says no: the host is told on the live screen."""
    stream = _get_stream_or_404(stream_id, lock=True)
    invite = _get_invite_for_user_or_404(stream, invite_id, user_id)
    if invite.status != "pending":
        raise ApiError("This invitation is no longer available.", 409, "invite_not_pending")
    participant_repository.set_invite_status(invite, "rejected")
    name = invite.user.username
    notification_service.create_notification(
        stream.host_id, "live_invite_rejected", "Invitation declined", f"{name} declined your invitation."
    )
    _queue_invite_update(stream, invite, "rejected")
    db.session.commit()
    return {"invite": _invite_dict(invite, stream)}


def heartbeat(stream_id, user_id):
    """Sent every few seconds by the live screen. For the host it proves the app is still there (so the
    stream is not ended by mistake); for a viewer it puts them back after a dropped connection.
    The answer carries the stream status, so the app also learns when the live has ended."""
    stream = _get_stream_or_404(stream_id)
    if user_id == stream.host_id:
        if stream.status != "ended":
            _touch_host(stream)
    else:
        restore_dropped_member(stream, user_id)
    db.session.commit()
    return {"stream_id": stream.id, "status": stream.status}


# --- Host: mute the people on the stage -----------------------------------------
# Muting is only for the guests the host approved to be on the live with him.
# It switches off a guest's microphone. Viewers are never muted and can always comment.
def _get_active_guest_or_error(stream, user_id):
    participant = participant_repository.get_participant(stream.id, user_id)
    if not participant or participant.status != "active" or participant.role != "guest":
        raise ApiError("Only a guest who is on the live stream with you can be muted.", 400, "not_a_guest")
    return participant


def _queue_mute_state(stream_id):
    """The host's screen learns who is muted (it also reaches the host's other phones)."""
    realtime_service.queue_event(
        "stream:mute_state",
        dict(realtime_service.mute_snapshot(stream_id), stream_id=stream_id),
        realtime_service.user_room(live_stream_repository.get_stream(stream_id).host_id),
    )


def mute_participant(stream_id, target_id, host_id, muted):
    """Host only: mute (or unmute) the microphone of one guest on the stage."""
    stream = _get_stream_or_404(stream_id)
    _require_host(stream, host_id)
    _require_live(stream)
    if target_id == host_id:
        raise ApiError("You cannot mute yourself.", 400)
    _get_active_guest_or_error(stream, target_id)

    if muted:
        realtime_service.mute_user(stream.id, target_id)
    else:
        realtime_service.unmute_user(stream.id, target_id)
    realtime_service.queue_event(
        "stream:mute", {"stream_id": stream.id, "muted": bool(muted)}, realtime_service.user_room(target_id)
    )
    _queue_mute_state(stream.id)
    _queue_participants(stream.id)
    return {"user_id": target_id, "muted": bool(muted), **realtime_service.mute_snapshot(stream.id)}


def mute_everyone(stream_id, host_id, muted):
    """Host only: mute (or unmute) every guest on the stage. The host and the viewers are not touched.
    While "mute all" is on, a guest who is approved later also starts muted."""
    stream = _get_stream_or_404(stream_id)
    _require_host(stream, host_id)
    _require_live(stream)

    if muted:
        realtime_service.mute_all(stream.id)
    else:
        realtime_service.unmute_all(stream.id)
    for person in participant_repository.list_stage_participants(stream.id):
        if person.role == "guest":
            realtime_service.queue_event(
                "stream:mute", {"stream_id": stream.id, "muted": bool(muted)}, realtime_service.user_room(person.user_id)
            )
    _queue_mute_state(stream.id)
    _queue_participants(stream.id)
    return {"muted": bool(muted), **realtime_service.mute_snapshot(stream.id)}


# --- WebSocket support --------------------------------------------------------
def verify_stream_member(stream_id, user_id):
    """Used when a socket asks to enter a stream's real-time room: only people who joined may."""
    stream = _get_stream_or_404(stream_id)
    if stream.status == "ended":
        raise ApiError("This live stream has already ended.", 409, "stream_ended")
    _check_not_blocked(stream, user_id)
    participant = require_active_member(stream, user_id)
    if participant.role == "host":
        _touch_host(stream)
    result = {
        "stream_id": stream.id,
        "role": participant.role,
        "viewer_count": participant_repository.count_audience(stream.id),
        "like_count": stream.like_count,
        "overlay": _overlay_dict(stream),
        "featured_user_id": _featured_user_id(stream),
        "muted": participant.role == "guest" and realtime_service.is_muted(stream.id, user_id),
    }
    if participant.role == "host":
        result.update(realtime_service.mute_snapshot(stream.id))  # the host screen shows who is muted
    invite = _live_pending_invite(stream, user_id)
    if invite:
        result["pending_invite"] = _invite_dict(invite, stream)  # an invitation sent while the socket was down
    db.session.commit()
    return result


def handle_disconnect(user_id, stream_id):
    """A viewer/guest lost their connection and did not come back: treat them as having left.

    The host is never removed automatically; the host ends the stream explicitly.
    """
    stream = live_stream_repository.get_stream(stream_id)
    if not stream or stream.status != "live" or user_id == stream.host_id:
        return
    participant = participant_repository.get_participant(stream_id, user_id)
    if not participant or participant.status != "active":
        return
    was_guest = participant.role == "guest"
    # "dropped" (not "left"): the app may still be on the live screen. The next time it talks to the
    # server, restore_dropped_member() puts the person back (a guest keeps the stage spot for a while).
    participant_repository.deactivate_participant(participant, "dropped")
    participant_repository.cancel_pending_requests(stream_id, user_id)
    participant_repository.cancel_pending_invites(stream_id, user_id)
    _queue_viewer_count(stream_id)
    if was_guest:
        realtime_service.forget_user(stream_id, user_id)
        _queue_participants(stream_id)
    db.session.commit()
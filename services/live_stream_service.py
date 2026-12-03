"""Live-stream business logic: sessions, joining, guest requests and moderation.

VideoSDK itself is only called through videosdk_service.py.
Rules: the host starts/ends the stream and manages guests. Viewers join, like,
and may ask to join as guests. Stage = host + guests, limited by max_participants.
"""
import logging

from sqlalchemy.exc import IntegrityError

from extensions import db
from model.model import iso
from repository import follow_repository, live_stream_repository, participant_repository
from services import notification_service, profile_service, realtime_service, videosdk_service, wallet_service
from services.api_service import ApiError, format_count
from services.videosdk_service import VideoSdkError

logger = logging.getLogger(__name__)


# --- Small helpers ----------------------------------------------------------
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
    return [
        dict(
            profile_service.user_brief(p.user),
            role=p.role,
            muted=p.role == "guest" and realtime_service.is_muted(stream_id, p.user_id),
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


def _queue_participants(stream_id):
    realtime_service.queue_event(
        "stream:participants",
        {"stream_id": stream_id, "participants": _participants_payload(stream_id)},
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


def get_my_active_stream(host_id):
    """The host's own stream that is still open (so the app can offer to rejoin it)."""
    stream = live_stream_repository.get_active_stream_for_host(host_id)
    if not stream:
        return {"stream": None}
    return {"stream": _stream_dict(stream, participant_repository.count_audience(stream.id))}


def list_viewers(stream_id, host_id):
    """Host only: the people watching right now."""
    stream = _get_stream_or_404(stream_id)
    _require_host(stream, host_id)
    rows = participant_repository.list_audience(stream.id)
    return {"viewers": [dict(profile_service.user_brief(p.user), role=p.role) for p in rows]}


# --- Automatic end when the host is gone --------------------------------------
HOST_ABSENT_LIMIT_SECONDS = 5 * 60  # a stream without its host this long is ended
_host_absent_since = {}  # stream id -> time (monotonic) when the host was first seen missing


def end_streams_without_host(host_is_present, now):
    """Called every ~30 seconds. host_is_present(host_id, stream_id) says whether the host
    is connected to the live room. A stream whose host has been missing for
    HOST_ABSENT_LIMIT_SECONDS is ended. Returns the number of streams ended."""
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
        locked = _get_stream_or_404(stream.id, lock=True)
        _finish_stream(locked)
        _host_absent_since.pop(stream.id, None)
        logger.info("Stream %s ended automatically: the host was away for 5 minutes.", stream.id)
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
    data = _stream_dict(stream, participant_repository.count_audience(stream.id), is_following)
    data["participants"] = _participants_payload(stream.id)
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
        role = "host"
    else:
        _check_not_blocked(stream, user_id)
        _require_live(stream)
        participant = _get_or_create_participant(stream.id, user_id)
        if participant.status != "active":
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
    participant = participant_repository.get_participant(stream.id, user_id)
    if not participant or participant.status != "active":
        raise ApiError("Join the live stream first.", 403, "not_in_stream")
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

    participant = participant_repository.get_participant(stream.id, user_id)
    if not participant or participant.status != "active":
        raise ApiError("Join the live stream first.", 403, "not_in_stream")
    if participant.role == "guest":
        raise ApiError("You are already a guest in this live stream.", 409, "already_guest")
    if participant_repository.get_pending_request(stream.id, user_id):
        raise ApiError("You already have a pending request.", 409, "request_pending")
    if participant_repository.count_active_by_roles(stream.id, ["host", "guest"]) >= stream.max_participants:
        raise ApiError("The live stream is full.", 409, "stream_full")

    try:
        join_request = participant_repository.create_join_request(stream.id, user_id)
        requester = join_request.user
        notification_service.create_notification(
            stream.host_id, "join_request", "New join request", f"{requester.full_name} wants to join your live stream."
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
    participant = participant_repository.get_participant(stream.id, user_id)
    if not participant or participant.status != "active":
        raise ApiError("Join the live stream first.", 403, "not_in_stream")
    result = {
        "stream_id": stream.id,
        "role": participant.role,
        "viewer_count": participant_repository.count_audience(stream.id),
        "like_count": stream.like_count,
        "muted": participant.role == "guest" and realtime_service.is_muted(stream.id, user_id),
    }
    if participant.role == "host":
        result.update(realtime_service.mute_snapshot(stream.id))  # the host screen shows who is muted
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
    participant_repository.deactivate_participant(participant, "left")
    participant_repository.cancel_pending_requests(stream_id, user_id)
    _queue_viewer_count(stream_id)
    if was_guest:
        realtime_service.forget_user(stream_id, user_id)
        _queue_participants(stream_id)
    db.session.commit()
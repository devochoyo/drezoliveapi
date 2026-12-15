"""Database functions for live-stream participants and join requests."""
from sqlalchemy import case, func

from extensions import db
from model.model import JoinRequest, LiveInvite, LiveParticipant, utcnow


# --- Participants -----------------------------------------------------------
def get_participant(stream_id, user_id):
    return LiveParticipant.query.filter_by(stream_id=stream_id, user_id=user_id).first()


def create_participant(stream_id, user_id, role):
    participant = LiveParticipant(stream_id=stream_id, user_id=user_id, role=role, status="active")
    db.session.add(participant)
    db.session.flush()
    return participant


def activate_participant(participant, role):
    participant.role = role
    participant.status = "active"
    participant.joined_at = utcnow()
    participant.left_at = None
    db.session.flush()


def restore_participant(participant, role):
    """Puts someone whose connection dropped back on the stream (keeps their original join time,
    so a guest does not jump to the end of the stage)."""
    participant.role = role
    participant.status = "active"
    participant.left_at = None
    db.session.flush()


def deactivate_participant(participant, status="left", role=None):
    participant.status = status
    participant.left_at = utcnow()
    if role:
        participant.role = role
    db.session.flush()


def deactivate_all(stream_id):
    LiveParticipant.query.filter_by(stream_id=stream_id, status="active").update(
        {"status": "left", "left_at": utcnow()}, synchronize_session=False
    )
    db.session.flush()


def list_stage_participants(stream_id):
    """Host and guests currently on stage. Host first, then guests by join time."""
    return (
        LiveParticipant.query.filter(
            LiveParticipant.stream_id == stream_id,
            LiveParticipant.status == "active",
            LiveParticipant.role.in_(["host", "guest"]),
        )
        .order_by(case((LiveParticipant.role == "host", 0), else_=1), LiveParticipant.joined_at)
        .all()
    )


def count_active_by_roles(stream_id, roles):
    return LiveParticipant.query.filter(
        LiveParticipant.stream_id == stream_id,
        LiveParticipant.status == "active",
        LiveParticipant.role.in_(roles),
    ).count()


def count_audience(stream_id):
    """Viewer count shown in the app: viewers + guests (the host is not counted)."""
    return count_active_by_roles(stream_id, ["viewer", "guest"])


def list_audience(stream_id):
    """Viewers and guests currently in the stream (the host is not included), newest first."""
    return (
        LiveParticipant.query.filter(
            LiveParticipant.stream_id == stream_id,
            LiveParticipant.status == "active",
            LiveParticipant.role.in_(["viewer", "guest"]),
        )
        .order_by(LiveParticipant.joined_at.desc())
        .all()
    )


def audience_count_map(stream_ids):
    if not stream_ids:
        return {}
    rows = (
        db.session.query(LiveParticipant.stream_id, func.count(LiveParticipant.id))
        .filter(
            LiveParticipant.stream_id.in_(stream_ids),
            LiveParticipant.status == "active",
            LiveParticipant.role.in_(["viewer", "guest"]),
        )
        .group_by(LiveParticipant.stream_id)
        .all()
    )
    return {stream_id: count for stream_id, count in rows}


# --- Join requests ----------------------------------------------------------
def create_join_request(stream_id, user_id):
    join_request = JoinRequest(stream_id=stream_id, user_id=user_id, status="pending")
    db.session.add(join_request)
    db.session.flush()
    return join_request


def get_join_request(request_id):
    return db.session.get(JoinRequest, request_id)


def get_pending_request(stream_id, user_id):
    return JoinRequest.query.filter_by(stream_id=stream_id, user_id=user_id, status="pending").first()


def list_pending_requests(stream_id):
    return (
        JoinRequest.query.filter_by(stream_id=stream_id, status="pending")
        .order_by(JoinRequest.created_at)
        .all()
    )


def set_request_status(join_request, status):
    join_request.status = status
    join_request.resolved_at = utcnow()
    db.session.flush()


def cancel_pending_requests(stream_id, user_id=None):
    """Cancel pending requests of one user, or of everyone when user_id is None."""
    query = JoinRequest.query.filter_by(stream_id=stream_id, status="pending")
    if user_id is not None:
        query = query.filter_by(user_id=user_id)
    query.update({"status": "cancelled", "resolved_at": utcnow()}, synchronize_session=False)
    db.session.flush()


# --- Host invitations -------------------------------------------------------
def create_invite(stream_id, user_id):
    invite = LiveInvite(stream_id=stream_id, user_id=user_id, status="pending")
    db.session.add(invite)
    db.session.flush()
    return invite


def get_invite(invite_id):
    return db.session.get(LiveInvite, invite_id)


def get_pending_invite(stream_id, user_id):
    return LiveInvite.query.filter_by(stream_id=stream_id, user_id=user_id, status="pending").first()


def pending_invite_user_ids(stream_id):
    """The viewers who currently have an unanswered invitation (the host's list shows 'Invited')."""
    rows = db.session.query(LiveInvite.user_id).filter_by(stream_id=stream_id, status="pending").all()
    return {user_id for (user_id,) in rows}


def set_invite_status(invite, status):
    invite.status = status
    invite.resolved_at = utcnow()
    db.session.flush()


def cancel_pending_invites(stream_id, user_id=None):
    """Cancel the pending invitations of one viewer, or of everyone when user_id is None."""
    query = LiveInvite.query.filter_by(stream_id=stream_id, status="pending")
    if user_id is not None:
        query = query.filter_by(user_id=user_id)
    query.update({"status": "cancelled", "resolved_at": utcnow()}, synchronize_session=False)
    db.session.flush()


def list_active_for_user(user_id):
    return LiveParticipant.query.filter_by(user_id=user_id, status="active").all()

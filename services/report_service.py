"""Users reporting a live stream to the admin, and hosts reporting a person on their live."""
from extensions import db
from repository import live_stream_repository, participant_repository, report_repository
from services.api_service import ApiError

REASONS = ("nudity", "harassment", "scam", "violence", "underage", "other")
MAX_DETAILS_LENGTH = 500


def _clean(reason, details):
    reason = str(reason or "").strip().lower()
    if reason not in REASONS:
        raise ApiError("Choose a reason for your report.", 400)
    details = str(details or "").strip()
    if not details:
        raise ApiError("Tell us what happened.", 400)
    if len(details) > MAX_DETAILS_LENGTH:
        raise ApiError(f"Your report can have at most {MAX_DETAILS_LENGTH} characters.", 400)
    return reason, details


def create_report(stream_id, reporter_id, reason, details):
    reason, details = _clean(reason, details)

    stream = live_stream_repository.get_stream(stream_id)
    if not stream:
        raise ApiError("Live stream not found.", 404)
    if stream.host_id == reporter_id:
        raise ApiError("You cannot report your own live stream.", 400)

    # One waiting report per person per stream: sending again updates it, so nobody can flood the admin
    report = report_repository.get_open_report(stream.id, reporter_id)
    if report:
        report.reason, report.details = reason, details
    else:
        report = report_repository.create_report(stream.id, reporter_id, stream.host_id, reason, details)
    db.session.commit()
    return {"report_id": report.id}


def create_user_report(stream_id, host_id, target_id, reason, details):
    """The host reports a viewer or guest of their own live stream to the admin."""
    reason, details = _clean(reason, details)
    stream = live_stream_repository.get_stream(stream_id)
    if not stream:
        raise ApiError("Live stream not found.", 404)
    if stream.host_id != host_id:
        raise ApiError("Only the host can do this.", 403, "not_host")
    if target_id == host_id:
        raise ApiError("You cannot report yourself.", 400)
    if not participant_repository.get_participant(stream.id, target_id):
        raise ApiError("This person was not on your live stream.", 404)

    report = report_repository.get_open_report(stream.id, host_id, target_id)
    if report:
        report.reason, report.details = reason, details
    else:
        report = report_repository.create_report(stream.id, host_id, stream.host_id, reason, details, target_id)
    db.session.commit()
    return {"report_id": report.id}

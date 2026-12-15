"""Users reporting a live stream to the admin."""
from extensions import db
from repository import live_stream_repository, report_repository
from services.api_service import ApiError

REASONS = ("nudity", "harassment", "scam", "violence", "underage", "other")
MAX_DETAILS_LENGTH = 500


def create_report(stream_id, reporter_id, reason, details):
    reason = str(reason or "").strip().lower()
    if reason not in REASONS:
        raise ApiError("Choose a reason for your report.", 400)
    details = str(details or "").strip()
    if not details:
        raise ApiError("Tell us what happened.", 400)
    if len(details) > MAX_DETAILS_LENGTH:
        raise ApiError(f"Your report can have at most {MAX_DETAILS_LENGTH} characters.", 400)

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

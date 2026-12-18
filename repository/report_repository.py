"""Database functions for live stream reports (the caller commits)."""
from extensions import db
from model.model import LiveReport


def get_report(report_id, lock=False):
    query = LiveReport.query.filter_by(id=report_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def get_open_report(stream_id, reporter_id, reported_user_id=None):
    return LiveReport.query.filter_by(
        stream_id=stream_id, reporter_id=reporter_id, reported_user_id=reported_user_id, status="new"
    ).first()


def create_report(stream_id, reporter_id, host_id, reason, details, reported_user_id=None):
    report = LiveReport(
        stream_id=stream_id, reporter_id=reporter_id, host_id=host_id, reason=reason, details=details,
        reported_user_id=reported_user_id,
    )
    db.session.add(report)
    db.session.flush()
    return report


def list_reports(status, limit, offset):
    query = LiveReport.query
    if status:
        query = query.filter(LiveReport.status == status)
    total = query.count()
    rows = query.order_by(LiveReport.id.desc()).limit(limit).offset(offset).all()
    return rows, total


def count_new():
    return LiveReport.query.filter_by(status="new").count()


def resolve_open_reports(user_id, status, resolved_at):
    """Closes the waiting reports about this person (as the reported host or as the reported viewer/guest)."""
    LiveReport.query.filter(
        LiveReport.status == "new",
        db.or_(
            db.and_(LiveReport.reported_user_id.is_(None), LiveReport.host_id == user_id),
            LiveReport.reported_user_id == user_id,
        ),
    ).update({"status": status, "resolved_at": resolved_at}, synchronize_session=False)
    db.session.flush()

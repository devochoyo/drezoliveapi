"""Database functions for live stream reports (the caller commits)."""
from extensions import db
from model.model import LiveReport


def get_report(report_id, lock=False):
    query = LiveReport.query.filter_by(id=report_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def get_open_report(stream_id, reporter_id):
    return LiveReport.query.filter_by(stream_id=stream_id, reporter_id=reporter_id, status="new").first()


def create_report(stream_id, reporter_id, host_id, reason, details):
    report = LiveReport(
        stream_id=stream_id, reporter_id=reporter_id, host_id=host_id, reason=reason, details=details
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


def resolve_open_reports(host_id, status, resolved_at):
    LiveReport.query.filter_by(host_id=host_id, status="new").update(
        {"status": status, "resolved_at": resolved_at}, synchronize_session=False
    )
    db.session.flush()

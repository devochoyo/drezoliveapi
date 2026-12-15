"""Shared helpers: the JSON response format, one error class and input validation."""
import math

from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity


class ApiError(Exception):
    """Raise this anywhere in a service. app.py turns it into a JSON error response."""

    def __init__(self, message, status_code=400, error_code=None, extra=None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.extra = extra  # extra fields for the error answer, e.g. {"reason": ...}


def success_response(message="Success.", data=None, status_code=200):
    body = {"success": True, "message": message, "data": data if data is not None else {}}
    return jsonify(body), status_code


def error_response(message, status_code=400, error_code=None, extra=None):
    body = {"success": False, "message": message}
    if error_code:
        body["error_code"] = error_code
    if extra:
        body.update(extra)
    return jsonify(body), status_code


def get_current_user_id():
    """The logged-in user's id, taken from the JWT access token."""
    return int(get_jwt_identity())


def get_json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Request body must be valid JSON.", 400)
    return data


def get_optional_json_body():
    """Like get_json_body, but an empty body is fine (returns {})."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def require_fields(data, fields):
    missing = [name for name in fields if data.get(name) in (None, "")]
    if missing:
        raise ApiError("Missing required field(s): " + ", ".join(missing), 400)


def to_positive_int(value, field_name):
    """Accepts 5 or "5". Rejects 0, negatives, decimals, booleans and text."""
    if isinstance(value, (bool, float)):
        raise ApiError(f"{field_name} must be a whole number.", 400)
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{field_name} must be a whole number.", 400)
    if number <= 0:
        raise ApiError(f"{field_name} must be greater than zero.", 400)
    return number


def get_pagination(default_per_page=20, max_per_page=50):
    """Reads ?page= and ?per_page= from the URL."""
    try:
        page = int(request.args.get("page", 1))
        per_page = int(request.args.get("per_page", default_per_page))
    except ValueError:
        raise ApiError("page and per_page must be numbers.", 400)
    page = max(page, 1)
    per_page = min(max(per_page, 1), max_per_page)
    return page, per_page


def format_count(number):
    """1200 -> '1.2K', 1000000 -> '1M', 950 -> '950'."""
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if number >= limit:
            value = math.floor(number / limit * 10) / 10  # round down to 1 decimal
            return f"{value:.1f}".rstrip("0").rstrip(".") + suffix
    return str(number)


def get_cursor_pagination(default_limit=30, max_limit=100):
    """Reads ?limit= and ?before_id= (used for chat history)."""
    try:
        limit = int(request.args.get("limit", default_limit))
        before_id = request.args.get("before_id")
        before_id = int(before_id) if before_id else None
    except ValueError:
        raise ApiError("limit and before_id must be numbers.", 400)
    return min(max(limit, 1), max_limit), before_id

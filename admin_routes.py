"""Admin dashboard endpoints.

Pages:  GET /admin (dashboard), GET /admin/login
JSON:   everything under /admin/api/...  (needs the admin session cookie, see admin_service.py)

Like routes.py, each route only reads the request, calls a service and returns JSON.
"""
import os
from functools import wraps

from flask import redirect, request, send_from_directory

from blueprint import admin_bp
from services import admin_service, app_config_service
from services.api_service import ApiError, get_json_body, get_pagination, success_response

UI_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "admin_ui")
ASSET_FILES = ("admin.css", "admin.js", "login.js")


def _require_xhr_header():
    """Browsers cannot add this header from another site without our permission (CSRF protection)."""
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        raise ApiError("Invalid request.", 403, "bad_request")


def admin_required(view):
    """Only a logged-in admin may call the endpoint."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        admin_service.require_admin()
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            _require_xhr_header()
        return view(*args, **kwargs)

    return wrapper


def _search_text():
    return request.args.get("search", "").strip()[:100]


@admin_bp.after_request
def admin_security_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if response.mimetype == "text/html":
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: https:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
    return response


# ===========================================================================
# Pages
# ===========================================================================
@admin_bp.route("/admin", methods=["GET"], strict_slashes=False)
def admin_dashboard_page():
    if not admin_service.current_admin():
        return redirect("/admin/login")
    return send_from_directory(UI_FOLDER, "dashboard.html")


@admin_bp.route("/admin/login", methods=["GET"])
def admin_login_page():
    if admin_service.current_admin():
        return redirect("/admin")
    return send_from_directory(UI_FOLDER, "login.html")


@admin_bp.route("/admin/assets/<name>", methods=["GET"])
def admin_asset(name):
    if name not in ASSET_FILES:  # only our own three files can ever be served
        raise ApiError("Not found.", 404)
    return send_from_directory(UI_FOLDER, name)


# ===========================================================================
# Login
# ===========================================================================
@admin_bp.route("/admin/api/login", methods=["POST"])
def admin_api_login():
    _require_xhr_header()
    data = get_json_body()
    return success_response("Login successful.", admin_service.login(data.get("email"), data.get("password")))


@admin_bp.route("/admin/api/logout", methods=["POST"])
@admin_required
def admin_api_logout():
    return success_response("Logged out.", admin_service.logout())


@admin_bp.route("/admin/api/me", methods=["GET"])
@admin_required
def admin_api_me():
    return success_response("OK.", admin_service.require_admin())


# ===========================================================================
# Overview, users, purchases
# ===========================================================================
@admin_bp.route("/admin/api/overview", methods=["GET"])
@admin_required
def admin_api_overview():
    return success_response("Overview loaded.", admin_service.get_overview())


@admin_bp.route("/admin/api/users", methods=["GET"])
@admin_required
def admin_api_users():
    page, per_page = get_pagination(default_per_page=25, max_per_page=100)
    return success_response("Users loaded.", admin_service.list_users(_search_text(), page, per_page))


@admin_bp.route("/admin/api/users/<int:user_id>", methods=["GET"])
@admin_required
def admin_api_user(user_id):
    return success_response("User loaded.", admin_service.get_user(user_id))


@admin_bp.route("/admin/api/users/<int:user_id>/credit-coins", methods=["POST"])
@admin_required
def admin_api_credit_coins(user_id):
    data = get_json_body()
    result = admin_service.credit_user_coins(user_id, data.get("coins"))
    return success_response("Coins credited.", result)


@admin_bp.route("/admin/api/purchases", methods=["GET"])
@admin_required
def admin_api_purchases():
    page, per_page = get_pagination(default_per_page=25, max_per_page=100)
    return success_response("Purchases loaded.", admin_service.list_purchases(_search_text(), page, per_page))


@admin_bp.route("/admin/api/users/<int:user_id>/suspend", methods=["POST"])
@admin_required
def admin_api_suspend_user(user_id):
    data = get_json_body()
    return success_response("Account suspended.", admin_service.suspend_user(user_id, data.get("reason")))


@admin_bp.route("/admin/api/users/<int:user_id>/unsuspend", methods=["POST"])
@admin_required
def admin_api_unsuspend_user(user_id):
    return success_response("Account restored.", admin_service.unsuspend_user(user_id))


@admin_bp.route("/admin/api/reports", methods=["GET"])
@admin_required
def admin_api_reports():
    page, per_page = get_pagination(default_per_page=25, max_per_page=100)
    return success_response("Reports loaded.", admin_service.list_reports(request.args.get("status"), page, per_page))


@admin_bp.route("/admin/api/reports/<int:report_id>/dismiss", methods=["POST"])
@admin_required
def admin_api_dismiss_report(report_id):
    return success_response("Report dismissed.", admin_service.dismiss_report(report_id))


# ===========================================================================
# Withdrawals
# ===========================================================================
@admin_bp.route("/admin/api/withdrawals", methods=["GET"])
@admin_required
def admin_api_withdrawals():
    page, per_page = get_pagination(default_per_page=20, max_per_page=100)
    return success_response(
        "Withdrawals loaded.", admin_service.list_withdrawals(request.args.get("status"), page, per_page)
    )


@admin_bp.route("/admin/api/withdrawals/<int:withdrawal_id>", methods=["GET"])
@admin_required
def admin_api_withdrawal(withdrawal_id):
    return success_response("Withdrawal loaded.", admin_service.get_withdrawal(withdrawal_id))


@admin_bp.route("/admin/api/withdrawals/<int:withdrawal_id>/status", methods=["POST"])
@admin_required
def admin_api_withdrawal_status(withdrawal_id):
    data = get_json_body()
    result = admin_service.update_withdrawal(withdrawal_id, data.get("status"), data.get("note"))
    return success_response("Withdrawal updated.", result)


# ===========================================================================
# Live streams
# ===========================================================================
@admin_bp.route("/admin/api/live-streams", methods=["GET"])
@admin_required
def admin_api_live_streams():
    page, per_page = get_pagination(default_per_page=25, max_per_page=100)
    return success_response(
        "Live streams loaded.", admin_service.list_live_streams(request.args.get("status"), page, per_page)
    )


@admin_bp.route("/admin/api/live-streams/<int:stream_id>/end", methods=["POST"])
@admin_required
def admin_api_end_live_stream(stream_id):
    return success_response("Live stream ended.", admin_service.end_live_stream(stream_id))


# ===========================================================================
# Settings (prices / rates), exchange rates, coin packages
# ===========================================================================
@admin_bp.route("/admin/api/settings", methods=["GET"])
@admin_required
def admin_api_settings():
    return success_response("Settings loaded.", admin_service.get_settings())


@admin_bp.route("/admin/api/settings", methods=["PUT"])
@admin_required
def admin_api_update_settings():
    return success_response("Settings saved.", admin_service.update_settings(get_json_body()))


@admin_bp.route("/admin/api/gift-items", methods=["GET"])
@admin_required
def admin_api_gift_items():
    return success_response("Gift items loaded.", admin_service.list_gift_items())


@admin_bp.route("/admin/api/gift-items/<int:item_id>", methods=["PUT"])
@admin_required
def admin_api_update_gift_item(item_id):
    return success_response("Gift item updated.", admin_service.update_gift_item(item_id, get_json_body()))


@admin_bp.route("/admin/api/app-update", methods=["GET"])
@admin_required
def admin_api_get_app_update():
    return success_response("App update loaded.", app_config_service.admin_get_update())


@admin_bp.route("/admin/api/app-update", methods=["PUT"])
@admin_required
def admin_api_update_app_update():
    return success_response("App update saved.", app_config_service.admin_update_update(get_json_body()))


@admin_bp.route("/admin/api/layouts", methods=["GET"])
@admin_required
def admin_api_get_layouts():
    return success_response("Layouts loaded.", app_config_service.admin_get_layouts())


@admin_bp.route("/admin/api/layouts", methods=["PUT"])
@admin_required
def admin_api_update_layouts():
    return success_response("Layouts saved.", app_config_service.admin_update_layouts(get_json_body()))


@admin_bp.route("/admin/api/coin-packages", methods=["GET"])
@admin_required
def admin_api_coin_packages():
    return success_response("Coin packages loaded.", admin_service.list_packages())


@admin_bp.route("/admin/api/coin-packages", methods=["POST"])
@admin_required
def admin_api_create_coin_package():
    return success_response("Coin package created.", admin_service.create_package(get_json_body()), 201)


@admin_bp.route("/admin/api/coin-packages/<int:package_id>", methods=["PUT"])
@admin_required
def admin_api_update_coin_package(package_id):
    return success_response("Coin package updated.", admin_service.update_package(package_id, get_json_body()))

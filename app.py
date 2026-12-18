"""Application entry point: creates and configures the Flask app."""
import os
from datetime import timedelta

from dotenv import load_dotenv

# Load the root .env file before anything reads os.environ
load_dotenv()

from flask import Flask, jsonify, request  # noqa: E402
from sqlalchemy import text  # noqa: E402
from werkzeug.exceptions import HTTPException  # noqa: E402

from extensions import db, jwt, migrate, socketio  # noqa: E402
from repository import user_repository  # noqa: E402
from services import auth_service, realtime_service  # noqa: E402
from services.api_service import ApiError, error_response  # noqa: E402


def normalize_database_url(url):
    """Make sure SQLAlchemy uses the psycopg (v3) driver.

    Hosts like Render/Heroku give "postgres://" or "postgresql://".
    SQLAlchemy needs "postgresql+psycopg://" to use psycopg v3, which is
    the driver that has wheels for newer Python versions (3.13/3.14).
    URLs that already name a driver (e.g. postgresql+psycopg://) are kept.
    """
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def create_app():
    app = Flask(__name__)

    # --- Required settings -------------------------------------------------
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is missing. Add it to your .env file.")
    database_url = normalize_database_url(database_url)

    secret_key = os.environ.get("SECRET_KEY")
    jwt_secret_key = os.environ.get("JWT_SECRET_KEY")
    if not secret_key or not jwt_secret_key:
        raise RuntimeError("SECRET_KEY and JWT_SECRET_KEY must be set in your .env file.")

    # --- Flask / SQLAlchemy / JWT configuration ----------------------------
    app.config["SECRET_KEY"] = secret_key
    app.config["SQLALCHEMY_DATABASE_URI"] = database_url
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}
    app.config["JWT_SECRET_KEY"] = jwt_secret_key
    app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(
        minutes=int(os.environ.get("JWT_ACCESS_TOKEN_MINUTES", 30))
    )
    app.config["JWT_REFRESH_TOKEN_EXPIRES"] = timedelta(
        days=int(os.environ.get("JWT_REFRESH_TOKEN_DAYS", 30))
    )
    app.json.sort_keys = False

    # --- Admin dashboard session cookie (the mobile API uses Bearer tokens, not cookies) ----
    # The cookie is HttpOnly, only sent on /admin pages, and not sent from other websites.
    # It is Secure (https only) in production; set ADMIN_COOKIE_SECURE=false to override.
    cookie_secure_default = "true" if os.environ.get("APP_ENV") == "production" else "false"
    app.config["SESSION_COOKIE_NAME"] = "admin_session"
    app.config["SESSION_COOKIE_PATH"] = "/admin"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = (
        os.environ.get("ADMIN_COOKIE_SECURE", cookie_secure_default).strip().lower() in ("1", "true", "yes")
    )

    # --- Extensions ----------------------------------------------------------
    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    cors_origins = os.environ.get("SOCKETIO_CORS_ORIGINS", "*").strip()
    socketio.init_app(
        app,
        async_mode="threading",  # simple-websocket gives real WebSocket support; no Redis needed
        cors_allowed_origins="*" if cors_origins == "*" else [o.strip() for o in cors_origins.split(",") if o.strip()],
        ping_interval=25,
        ping_timeout=30,
    )

    # Importing the models lets Flask-Migrate see every table
    import model.model  # noqa: F401

    # --- Blueprints ----------------------------------------------------------
    import routes  # noqa: F401  (attaches the endpoints to the blueprints)
    import admin_routes  # noqa: F401  (admin dashboard pages and /admin/api endpoints)
    import sockets  # noqa: F401  (registers the WebSocket events)
    from blueprint import ALL_BLUEPRINTS

    for blueprint in ALL_BLUEPRINTS:
        app.register_blueprint(blueprint)

    # --- Health check (for load balancers / uptime monitors; no login needed) ---
    @app.get("/health")
    def health():
        try:
            db.session.execute(text("SELECT 1"))
        except Exception:
            db.session.rollback()
            app.logger.exception("Health check: database unreachable")
            return jsonify({"status": "unhealthy", "database": "down"}), 503
        return jsonify({"status": "ok", "database": "up"}), 200

    # Ends live streams whose host has been away for 5 minutes
    if os.environ.get("DISABLE_HOST_WATCHDOG", "").strip().lower() not in ("1", "true", "yes"):
        sockets.start_host_watchdog(app)

    # --- CORS (lets a web browser, e.g. Flutter web in Chrome, call the API) --
    # The mobile app does not need this. The API uses Bearer tokens, not
    # cookies, so allowing all origins is low risk. To lock it down later, set
    # CORS_ALLOWED_ORIGINS to a comma separated list of origins in the
    # environment (e.g. https://yourwebsite.com).
    cors_allowed = os.environ.get("CORS_ALLOWED_ORIGINS", "*").strip() or "*"
    cors_allowed_list = [o.strip() for o in cors_allowed.split(",") if o.strip()]

    @app.after_request
    def add_cors_headers(response):
        origin = request.headers.get("Origin", "")
        if "*" in cors_allowed_list:
            response.headers["Access-Control-Allow-Origin"] = "*"
        elif origin in cors_allowed_list:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, Accept"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        response.headers["Access-Control-Max-Age"] = "86400"
        return response

    # Real-time events queued by a service are sent only after the request succeeded
    @app.after_request
    def send_realtime_events(response):
        if response.status_code < 400:
            realtime_service.flush_pending()
        else:
            realtime_service.discard_pending()
        return response

    # --- JSON error handling -------------------------------------------------
    generic_messages = {
        400: "Invalid request.",
        404: "Not found.",
        405: "This action is not available.",
        413: "The file is too large.",
        415: "Unsupported request.",
        429: "Too many requests. Please slow down.",
    }

    @app.errorhandler(ApiError)
    def handle_api_error(error):
        # Server-side problems (e.g. the video service) are logged, never shown to the app
        if error.status_code >= 500:
            app.logger.error("API error %s (%s): %s", error.status_code, error.error_code, error.message)
            return error_response(
                "Something went wrong. Please try again in a moment.", error.status_code, error.error_code
            )
        return error_response(error.message, error.status_code, error.error_code, error.extra)

    @app.errorhandler(Exception)
    def handle_unexpected_error(error):
        if isinstance(error, HTTPException):
            code = error.code or 500
            if code >= 500:
                app.logger.error("HTTP error %s: %s", code, error.description)
            return error_response(generic_messages.get(code, "Something went wrong. Please try again."), code)
        db.session.rollback()
        app.logger.exception("Unexpected error")
        return error_response("Something went wrong. Please try again in a moment.", 500)

    # A suspended account is stopped on every logged-in request, even with a token made earlier
    @jwt.token_in_blocklist_loader
    def is_account_suspended(jwt_header, jwt_payload):
        user = user_repository.get_user_by_id(int(jwt_payload["sub"]))
        return user is not None and not user.is_active

    @jwt.revoked_token_loader
    def handle_suspended_account(jwt_header, jwt_payload):
        error = auth_service.suspended_error(user_repository.get_user_by_id(int(jwt_payload["sub"])))
        return error_response(error.message, error.status_code, error.error_code, error.extra)

    @jwt.unauthorized_loader
    def handle_missing_token(reason):
        return error_response("Authentication token is missing.", 401, "token_missing")

    @jwt.invalid_token_loader
    def handle_invalid_token(reason):
        return error_response("Authentication token is invalid.", 401, "token_invalid")

    @jwt.expired_token_loader
    def handle_expired_token(jwt_header, jwt_payload):
        return error_response("Authentication token has expired.", 401, "token_expired")

    return app


# Gunicorn uses this object: gunicorn -w 1 --threads 100 app:app
app = create_app()

if __name__ == "__main__":
    # Development server only. Use Gunicorn in production.
    socketio.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=os.environ.get("APP_ENV") == "development",
        allow_unsafe_werkzeug=True,
    )

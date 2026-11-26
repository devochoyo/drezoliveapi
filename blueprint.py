"""Blueprint creation. Endpoints are attached to these in routes.py."""
from flask import Blueprint

auth_bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")
users_bp = Blueprint("users", __name__, url_prefix="/api/v1/users")
follows_bp = Blueprint("follows", __name__, url_prefix="/api/v1/follows")
live_bp = Blueprint("live", __name__, url_prefix="/api/v1/live")
messages_bp = Blueprint("messages", __name__, url_prefix="/api/v1/messages")
notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/v1/notifications")
wallet_bp = Blueprint("wallet", __name__, url_prefix="/api/v1/wallet")
# Purchases and gifts share one blueprint: /api/v1/purchases/... and /api/v1/gifts/...
purchases_bp = Blueprint("purchases", __name__, url_prefix="/api/v1")
payouts_bp = Blueprint("payouts", __name__, url_prefix="/api/v1/payouts")
referrals_bp = Blueprint("referrals", __name__, url_prefix="/api/v1/referrals")
# Home feed posts, post likes and post comments
posts_bp = Blueprint("posts", __name__, url_prefix="/api/v1/posts")
# Admin dashboard: pages at /admin and /admin/login, JSON at /admin/api/... (full paths are set in admin_routes.py)
admin_bp = Blueprint("admin", __name__)

ALL_BLUEPRINTS = [
    auth_bp,
    users_bp,
    follows_bp,
    live_bp,
    messages_bp,
    notifications_bp,
    wallet_bp,
    purchases_bp,
    payouts_bp,
    referrals_bp,
    posts_bp,
    admin_bp,
]

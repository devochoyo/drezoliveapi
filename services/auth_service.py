"""Registration, login, token refresh and password reset."""
import hashlib
import logging
import os
import re
import secrets
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from flask_jwt_extended import create_access_token, create_refresh_token
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from model.model import utcnow
from repository import auth_repository, profile_repository, user_repository, wallet_repository
from services import referral_service
from services.api_service import ApiError

logger = logging.getLogger(__name__)

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,30}$")
RESET_TOKEN_MINUTES = 30
MINIMUM_AGE = 18


def _clean_email(value):
    return str(value or "").strip().lower()


def _validate_password(password):
    if not isinstance(password, str) or len(password) < 8:
        raise ApiError("Password must be at least 8 characters long.", 400)
    if len(password) > 128:
        raise ApiError("Password is too long.", 400)


def _require_adult(age):
    if isinstance(age, (bool, float)):
        raise ApiError("Select your age.", 400, "age_required")
    try:
        age = int(age)
    except (TypeError, ValueError):
        raise ApiError("Select your age.", 400, "age_required")
    if age < MINIMUM_AGE:
        raise ApiError("Sorry, you are not eligible to use this platform.", 403, "underage")
    if age > 120:
        raise ApiError("Select your age.", 400, "age_required")


def _auth_payload(user):
    """User info plus a fresh access token and refresh token."""
    identity = str(user.id)  # JWT subjects must be strings
    return {
        "user": {"id": user.id, "email": user.email, "username": user.username},
        "access_token": create_access_token(identity=identity),
        "refresh_token": create_refresh_token(identity=identity),
    }


def suspended_error(user):
    """What every request of a suspended account gets. The app opens its suspension page on it."""
    return ApiError(
        "Your account has been suspended.", 403, "account_suspended", {"reason": user.suspension_reason}
    )


def register(data):
    email = _clean_email(data.get("email"))
    username = str(data.get("username") or "").strip().lower()
    password = data.get("password")
    country = str(data.get("country") or "").strip().upper()
    referral_code = str(data.get("referral_code") or "").strip().upper()

    if not EMAIL_PATTERN.match(email) or len(email) > 255:
        raise ApiError("Enter a valid email address.", 400)
    if not USERNAME_PATTERN.match(username):
        raise ApiError("Username must be 3-30 characters: letters, numbers and underscores only.", 400)
    _require_adult(data.get("age"))
    _validate_password(password)
    if country and not (len(country) == 2 and country.isalpha()):
        raise ApiError("Country must be a 2-letter country code, e.g. NG.", 400)

    if user_repository.get_user_by_email(email):
        raise ApiError("This email is already registered.", 409, "email_taken")
    if user_repository.get_user_by_username(username):
        raise ApiError("This username is already taken.", 409, "username_taken")
    # The referral code is optional, but a code that was typed must belong to someone
    referrer = referral_service.find_referrer(referral_code) if referral_code else None

    try:
        user = user_repository.create_user(
            email,
            username,
            username,  # the platform only uses usernames; the old full_name column just mirrors it
            generate_password_hash(password),
            referral_service.generate_code(),
            referrer.id if referrer else None,
        )
        profile_repository.create_profile(user.id, country or None)
        wallet_repository.create_wallet(user.id)  # every user starts with an empty wallet
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ApiError("Email or username is already registered.", 409, "user_exists")
    return _auth_payload(user)


def login(email, password):
    user = user_repository.get_user_by_email(_clean_email(email))
    # Same message for "no such user" and "wrong password" so attackers learn nothing
    if not user or not isinstance(password, str) or not check_password_hash(user.password_hash, password):
        raise ApiError("Invalid email or password.", 401, "invalid_credentials")
    if not user.is_active:
        raise suspended_error(user)
    return _auth_payload(user)


def refresh_access_token(user_id):
    user = user_repository.get_user_by_id(user_id)
    if not user or not user.is_active:
        raise ApiError("Account not available.", 401, "invalid_user")
    return {"access_token": create_access_token(identity=str(user.id))}


def change_password(user_id, current_password, new_password):
    """Logged-in user changes the password (the Edit profile screen)."""
    user = user_repository.get_user_by_id(user_id)
    if not user or not user.is_active:
        raise ApiError("Account not available.", 401, "invalid_user")
    if not isinstance(current_password, str) or not check_password_hash(user.password_hash, current_password):
        raise ApiError("Your current password is not correct.", 403, "wrong_password")
    _validate_password(new_password)
    if new_password == current_password:
        raise ApiError("Choose a password that is different from the current one.", 400)
    user_repository.update_password(user, generate_password_hash(new_password))
    db.session.commit()
    return {}


# --- Password reset ---------------------------------------------------------
def _hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _send_reset_email(to_email, token):
    """Sends the reset code by SMTP. Returns False when SMTP is not configured or fails."""
    host = os.environ.get("SMTP_HOST")
    if not host:
        return False
    message = EmailMessage()
    message["Subject"] = "Reset your password"
    message["From"] = os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USERNAME", "")
    message["To"] = to_email
    message.set_content(
        f"Your password reset code is:\n\n{token}\n\n"
        f"It expires in {RESET_TOKEN_MINUTES} minutes. If you did not ask for this, ignore this email."
    )
    try:
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587)), timeout=10) as server:
            server.starttls()
            username = os.environ.get("SMTP_USERNAME")
            if username:
                server.login(username, os.environ.get("SMTP_PASSWORD", ""))
            server.send_message(message)
        return True
    except (smtplib.SMTPException, OSError) as error:
        logger.error("Could not send password reset email: %s", error)
        return False


def forgot_password(email):
    """Always answers the same way, so nobody can discover which emails are registered."""
    user = user_repository.get_user_by_email(_clean_email(email))
    result = {}
    if user and user.is_active:
        token = secrets.token_urlsafe(32)
        auth_repository.invalidate_reset_tokens(user.id)
        auth_repository.create_reset_token(
            user.id, _hash_token(token), utcnow() + timedelta(minutes=RESET_TOKEN_MINUTES)
        )
        db.session.commit()
        sent = _send_reset_email(user.email, token)
        # Development helper only: lets you test the flow without an email server
        if not sent and os.environ.get("APP_ENV") == "development":
            result["reset_token"] = token
    return result


def reset_password(token, new_password):
    _validate_password(new_password)
    if not isinstance(token, str):
        raise ApiError("Reset token is invalid or has expired.", 400, "invalid_reset_token")
    record = auth_repository.get_valid_reset_token(_hash_token(token), utcnow())
    if not record:
        raise ApiError("Reset token is invalid or has expired.", 400, "invalid_reset_token")
    user = user_repository.get_user_by_id(record.user_id)
    user_repository.update_password(user, generate_password_hash(new_password))
    auth_repository.mark_token_used(record)
    db.session.commit()
    return {}

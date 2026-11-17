"""Database functions for password-reset tokens."""
from extensions import db
from model.model import PasswordResetToken, utcnow


def create_reset_token(user_id, token_hash, expires_at):
    token = PasswordResetToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at)
    db.session.add(token)
    db.session.flush()
    return token


def invalidate_reset_tokens(user_id):
    """Mark every unused token of this user as used (only the newest link should work)."""
    PasswordResetToken.query.filter(
        PasswordResetToken.user_id == user_id,
        PasswordResetToken.used_at.is_(None),
    ).update({"used_at": utcnow()}, synchronize_session=False)
    db.session.flush()


def get_valid_reset_token(token_hash, now):
    return PasswordResetToken.query.filter(
        PasswordResetToken.token_hash == token_hash,
        PasswordResetToken.used_at.is_(None),
        PasswordResetToken.expires_at > now,
    ).first()


def mark_token_used(token):
    token.used_at = utcnow()
    db.session.flush()

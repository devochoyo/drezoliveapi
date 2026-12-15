"""Database functions for users."""
from extensions import db
from model.model import User


def create_user(email, username, full_name, password_hash, referral_code, referred_by_id=None):
    user = User(
        email=email,
        username=username,
        full_name=full_name,
        password_hash=password_hash,
        referral_code=referral_code,
        referred_by_id=referred_by_id,
    )
    db.session.add(user)
    db.session.flush()  # gives us user.id without committing yet
    return user


def get_user_by_id(user_id):
    return db.session.get(User, user_id)


def get_user_by_email(email):
    return User.query.filter_by(email=email).first()


def get_user_by_username(username):
    return User.query.filter_by(username=username).first()


def get_user_by_referral_code(referral_code):
    return User.query.filter_by(referral_code=referral_code).first()


def update_password(user, password_hash):
    user.password_hash = password_hash
    db.session.flush()


def update_username(user, username):
    user.username = username
    user.full_name = username  # the old column only mirrors the username
    db.session.flush()


def update_email(user, email):
    user.email = email
    db.session.flush()


def search_users(search, excluded_ids, limit, offset):
    """Active users, newest first. Optionally filtered by username."""
    query = User.query.filter(User.is_active.is_(True))
    if excluded_ids:
        query = query.filter(~User.id.in_(list(excluded_ids)))
    if search:
        pattern = f"%{search}%"
        query = query.filter(User.username.ilike(pattern))
    return query.order_by(User.id.desc()).limit(limit).offset(offset).all()

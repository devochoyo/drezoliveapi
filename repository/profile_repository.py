"""Database functions for profiles."""
from extensions import db
from model.model import Profile

EDITABLE_FIELDS = ("bio", "avatar_url", "country")


def create_profile(user_id, country=None):
    profile = Profile(user_id=user_id, country=country)
    db.session.add(profile)
    db.session.flush()
    return profile


def get_profile(user_id):
    return Profile.query.filter_by(user_id=user_id).first()


def update_profile(profile, fields):
    for name, value in fields.items():
        if name in EDITABLE_FIELDS:
            setattr(profile, name, value)
    db.session.flush()
    return profile

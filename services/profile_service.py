"""Profile logic: my profile, public profiles and the small user cards used in lists."""
import os
import uuid

from flask import current_app, request

from extensions import db
from model.model import iso
from repository import follow_repository, live_stream_repository, participant_repository, profile_repository, user_repository
from services.api_service import ApiError, format_count


def user_brief(user):
    """The small user card shown next to streams, comments and requests."""
    avatar = user.profile.avatar_url if user.profile else None
    return {"id": user.id, "username": user.username, "full_name": user.full_name, "avatar_url": avatar}


def user_rows(users, viewer_id):
    """User cards with followers count and 'is the viewer following them' (for list screens)."""
    ids = [user.id for user in users]
    counts = follow_repository.followers_count_map(ids)
    followed = follow_repository.following_set(viewer_id, ids)
    rows = []
    for user in users:
        row = user_brief(user)
        followers = counts.get(user.id, 0)
        row["followers_count"] = followers
        row["followers_display"] = format_count(followers)
        row["is_following"] = user.id in followed
        rows.append(row)
    return rows


def _get_user_or_404(user_id):
    user = user_repository.get_user_by_id(user_id)
    if not user or not user.is_active:
        raise ApiError("User not found.", 404)
    return user


def _profile_data(user):
    followers = follow_repository.count_followers(user.id)
    data = user_brief(user)
    data.update(
        {
            "bio": user.profile.bio if user.profile else None,
            "country": user.profile.country if user.profile else None,
            "followers_count": followers,
            "followers_display": format_count(followers),
            "following_count": follow_repository.count_following(user.id),
            "created_at": iso(user.created_at),
        }
    )
    return data


def get_my_profile(user_id):
    user = _get_user_or_404(user_id)
    data = _profile_data(user)
    data["email"] = user.email
    return data


def update_my_profile(user_id, data):
    user = _get_user_or_404(user_id)
    fields = {}

    if "full_name" in data:
        full_name = str(data["full_name"] or "").strip()
        if not 2 <= len(full_name) <= 120:
            raise ApiError("full_name must be between 2 and 120 characters.", 400)
        user_repository.update_full_name(user, full_name)

    if "bio" in data:
        bio = str(data["bio"] or "").strip()
        if len(bio) > 300:
            raise ApiError("bio can be at most 300 characters.", 400)
        fields["bio"] = bio

    if "avatar_url" in data:
        avatar_url = str(data["avatar_url"] or "").strip()
        if avatar_url and not avatar_url.startswith(("http://", "https://")):
            raise ApiError("avatar_url must be a full http(s) link.", 400)
        if len(avatar_url) > 500:
            raise ApiError("avatar_url is too long.", 400)
        fields["avatar_url"] = avatar_url

    if "country" in data:
        country = str(data["country"] or "").strip().upper()
        if country and not (len(country) == 2 and country.isalpha()):
            raise ApiError("country must be a 2-letter country code, e.g. NG.", 400)
        fields["country"] = country

    profile_repository.update_profile(user.profile, fields)
    db.session.commit()
    return get_my_profile(user_id)


def get_public_profile(target_id, viewer_id):
    """What another user sees when they open someone's profile."""
    user = _get_user_or_404(target_id)
    # If the profile owner blocked the viewer, pretend the profile does not exist
    if follow_repository.get_block(target_id, viewer_id):
        raise ApiError("User not found.", 404)

    data = _profile_data(user)
    data["is_self"] = target_id == viewer_id
    data["is_following"] = follow_repository.get_follow(viewer_id, target_id) is not None
    data["is_blocked"] = follow_repository.get_block(viewer_id, target_id) is not None

    # Live Stream section: null means "No live stream. This person is not yet live."
    stream = live_stream_repository.get_active_stream_for_host(target_id)
    if stream and stream.status == "live" and not data["is_blocked"]:
        data["live_stream"] = {
            "id": stream.id,
            "title": stream.title,
            "started_at": iso(stream.started_at),
            "viewer_count": participant_repository.count_audience(stream.id),
        }
    else:
        data["live_stream"] = None
    return data


# ---------------------------------------------------------------------------
# Profile picture upload
# ---------------------------------------------------------------------------
MAX_AVATAR_BYTES = 5 * 1024 * 1024  # 5 MB
AVATAR_URL_PATH = "/api/v1/users/avatars/"


def avatar_folder():
    """Folder where profile pictures are saved (set UPLOAD_FOLDER in .env to change it)."""
    base = os.environ.get("UPLOAD_FOLDER") or os.path.join(current_app.root_path, "uploads")
    folder = os.path.join(base, "avatars")
    os.makedirs(folder, exist_ok=True)
    return folder


def _detect_image_extension(head):
    """Checks the real file signature, not the file name the phone sent."""
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


def _public_base_url():
    configured = (os.environ.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    forwarded_proto = request.headers.get("X-Forwarded-Proto")
    root = request.url_root.rstrip("/")
    if forwarded_proto == "https" and root.startswith("http://"):
        root = "https://" + root[len("http://"):]
    return root


def _delete_old_avatar(old_url):
    if not old_url or AVATAR_URL_PATH not in old_url:
        return
    filename = os.path.basename(old_url.split(AVATAR_URL_PATH, 1)[1].split("?", 1)[0])
    path = os.path.join(avatar_folder(), filename)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass


def upload_my_avatar(user_id, file):
    """Saves an uploaded picture and stores its link as the user's avatar_url."""
    user = _get_user_or_404(user_id)
    if file is None or not file.filename:
        raise ApiError("Please choose a picture to upload.", 400)

    content = file.read(MAX_AVATAR_BYTES + 1)
    if len(content) > MAX_AVATAR_BYTES:
        raise ApiError("The picture is too large. Maximum size is 5 MB.", 413)
    extension = _detect_image_extension(content[:16])
    if not content or extension is None:
        raise ApiError("Only JPG, PNG or WEBP pictures are allowed.", 400)

    filename = f"user{user_id}_{uuid.uuid4().hex}.{extension}"
    with open(os.path.join(avatar_folder(), filename), "wb") as handle:
        handle.write(content)

    old_url = user.profile.avatar_url if user.profile else None
    new_url = f"{_public_base_url()}{AVATAR_URL_PATH}{filename}"
    profile_repository.update_profile(user.profile, {"avatar_url": new_url})
    db.session.commit()
    _delete_old_avatar(old_url)
    return get_my_profile(user_id)

"""Home feed logic: posts with pictures, likes, comments and the suggested feed.

The feed mixes two things, like a social-media home page:
  * posts, ranked by a simple "suggestion" score (fresh, popular and from people you follow first)
  * a live-stream section, placed right after the first post
"""
import os
import uuid
import zlib
from datetime import timedelta

from flask import current_app

from extensions import db
from model.model import iso, utcnow
from repository import follow_repository, live_stream_repository, participant_repository, post_repository
from services import live_stream_service, notification_service, profile_service, realtime_service
from services.api_service import ApiError, format_count

MAX_CAPTION_LENGTH = 2000
MAX_COMMENT_LENGTH = 500
MAX_IMAGES_PER_POST = 10
MAX_IMAGE_BYTES = 8 * 1024 * 1024  # 8 MB per picture
IMAGE_URL_PATH = "/api/v1/posts/images/"

FEED_WINDOW_DAYS = 30  # older posts are not suggested
FEED_CANDIDATE_LIMIT = 300  # how many recent posts are ranked per request
MAX_LIVE_IN_FEED = 10


# ---------------------------------------------------------------------------
# Picture storage (same approach as profile pictures)
# ---------------------------------------------------------------------------
def image_folder():
    """Folder where post pictures are saved (UPLOAD_FOLDER in .env changes the base)."""
    base = os.environ.get("UPLOAD_FOLDER") or os.path.join(current_app.root_path, "uploads")
    folder = os.path.join(base, "posts")
    os.makedirs(folder, exist_ok=True)
    return folder


def _image_url(filename):
    return f"{profile_service._public_base_url()}{IMAGE_URL_PATH}{filename}"


def _remove_files(filenames):
    for name in filenames:
        path = os.path.join(image_folder(), os.path.basename(name))
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# JSON shapes
# ---------------------------------------------------------------------------
def _post_dict(post, viewer_id, liked_ids, following_ids=None):
    author = profile_service.user_brief(post.user)
    if following_ids is not None:
        author["is_following"] = post.user_id in following_ids
    return {
        "id": post.id,
        "user": author,
        "caption": post.caption or "",
        "images": [{"id": image.id, "url": _image_url(image.filename)} for image in post.images],
        "like_count": post.like_count,
        "like_display": format_count(post.like_count),
        "comment_count": post.comment_count,
        "comment_display": format_count(post.comment_count),
        "is_liked": post.id in liked_ids,
        "is_mine": post.user_id == viewer_id,
        "created_at": iso(post.created_at),
    }


def _comment_dict(comment):
    return {
        "id": comment.id,
        "post_id": comment.post_id,
        "user": profile_service.user_brief(comment.user),
        "text": comment.text,
        "created_at": iso(comment.created_at),
    }


def _get_post_or_404(post_id, viewer_id):
    post = post_repository.get_post(post_id)
    if not post or not post.user.is_active:
        raise ApiError("Post not found.", 404)
    # A blocked person (either direction) never sees the post
    if post.user_id != viewer_id and post.user_id in follow_repository.blocked_user_ids_for(viewer_id):
        raise ApiError("Post not found.", 404)
    return post


# ---------------------------------------------------------------------------
# Create / read / delete
# ---------------------------------------------------------------------------
def create_post(user_id, caption, files):
    caption = (caption or "").strip()
    if len(caption) > MAX_CAPTION_LENGTH:
        raise ApiError(f"The caption can be at most {MAX_CAPTION_LENGTH} characters.", 400)
    files = [f for f in (files or []) if f and f.filename]
    if len(files) > MAX_IMAGES_PER_POST:
        raise ApiError(f"You can add at most {MAX_IMAGES_PER_POST} pictures to a post.", 400)
    if not caption and not files:
        raise ApiError("Write something or add a picture.", 400)

    saved = []
    try:
        for file in files:
            content = file.read(MAX_IMAGE_BYTES + 1)
            if len(content) > MAX_IMAGE_BYTES:
                raise ApiError("A picture is too large. Maximum size is 8 MB each.", 413)
            extension = profile_service._detect_image_extension(content[:16])
            if not content or extension is None:
                raise ApiError("Only JPG, PNG or WEBP pictures are allowed.", 400)
            filename = f"post{user_id}_{uuid.uuid4().hex}.{extension}"
            with open(os.path.join(image_folder(), filename), "wb") as handle:
                handle.write(content)
            saved.append(filename)

        post = post_repository.create_post(user_id, caption or None)
        for position, filename in enumerate(saved):
            post_repository.add_image(post, filename, position)
        db.session.commit()
        # Open Home screens reload by themselves (sent after the request succeeded)
        realtime_service.queue_feed_changed("post_created", post_id=post.id, user_id=user_id)
    except Exception:
        db.session.rollback()
        _remove_files(saved)  # do not leave pictures behind for a post that was not saved
        raise

    return _post_dict(post, user_id, set(), None)


def get_post(post_id, viewer_id):
    post = _get_post_or_404(post_id, viewer_id)
    liked = post_repository.liked_post_ids(viewer_id, [post.id])
    following = follow_repository.following_set(viewer_id, [post.user_id])
    return _post_dict(post, viewer_id, liked, following)


def delete_post(post_id, user_id):
    post = post_repository.get_post(post_id)
    if not post:
        raise ApiError("Post not found.", 404)
    if post.user_id != user_id:
        raise ApiError("You can only delete your own posts.", 403)
    filenames = [image.filename for image in post.images]
    post_repository.delete_post(post)
    db.session.commit()
    realtime_service.queue_feed_changed("post_deleted", post_id=post_id, user_id=user_id)
    _remove_files(filenames)
    return {"deleted": True}


# ---------------------------------------------------------------------------
# Likes
# ---------------------------------------------------------------------------
def like_post(post_id, user_id):
    """Idempotent: liking twice is fine. Returns the new state for the screen."""
    post = _get_post_or_404(post_id, user_id)
    added = post_repository.add_like(post.id, user_id)
    if added and post.user_id != user_id:
        me = profile_service.user_brief(db.session.get(type(post.user), user_id))
        notification_service.create_notification(
            post.user_id, "post_like", f"{me['username']} liked your post", (post.caption or "")[:100] or None
        )
    db.session.commit()
    db.session.refresh(post)
    return {"post_id": post.id, "is_liked": True, "like_count": post.like_count,
            "like_display": format_count(post.like_count)}


def unlike_post(post_id, user_id):
    post = _get_post_or_404(post_id, user_id)
    post_repository.remove_like(post.id, user_id)
    db.session.commit()
    db.session.refresh(post)
    return {"post_id": post.id, "is_liked": False, "like_count": post.like_count,
            "like_display": format_count(post.like_count)}


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------
def list_comments(post_id, viewer_id, page, per_page):
    post = _get_post_or_404(post_id, viewer_id)
    blocked = follow_repository.blocked_user_ids_for(viewer_id)
    items = post_repository.list_comments(post.id, per_page + 1, (page - 1) * per_page)
    has_more = len(items) > per_page
    items = [c for c in items[:per_page] if c.user_id not in blocked]
    return {
        "comments": [_comment_dict(c) for c in items],
        "comment_count": post.comment_count,
        "page": page,
        "per_page": per_page,
        "has_more": has_more,
    }


def add_comment(post_id, user_id, text):
    text = str(text or "").strip()
    if not text:
        raise ApiError("Write a comment first.", 400)
    if len(text) > MAX_COMMENT_LENGTH:
        raise ApiError(f"A comment can be at most {MAX_COMMENT_LENGTH} characters.", 400)

    post = _get_post_or_404(post_id, user_id)
    comment = post_repository.add_comment(post.id, user_id, text)
    if post.user_id != user_id:
        notification_service.create_notification(
            post.user_id, "post_comment", f"{comment.user.username} commented on your post", text[:100]
        )
    db.session.commit()
    db.session.refresh(post)
    data = _comment_dict(comment)
    data["comment_count"] = post.comment_count
    return data


def delete_comment(post_id, comment_id, user_id):
    comment = post_repository.get_comment(comment_id)
    if not comment or comment.post_id != post_id:
        raise ApiError("Comment not found.", 404)
    post = post_repository.get_post(post_id)
    if comment.user_id != user_id and post.user_id != user_id:
        raise ApiError("You cannot delete this comment.", 403)
    post_repository.delete_comment(comment)
    db.session.commit()
    db.session.refresh(post)
    return {"deleted": True, "comment_count": post.comment_count}


# ---------------------------------------------------------------------------
# The suggested Home feed
# ---------------------------------------------------------------------------
def _score_post(post, user_id, following_ids, bucket):
    """Higher = shown earlier. Fresh + popular + from people you follow."""
    age_hours = max((utcnow() - post.created_at).total_seconds() / 3600.0, 0.0)
    engagement = post.like_count + 2 * post.comment_count
    score = (engagement + 3) / ((age_hours + 2) ** 1.4)
    if post.user_id in following_ids:
        score *= 1.8
    if post.user_id == user_id:
        score *= 1.2  # you like to see your own post show up
    if post.images:
        score *= 1.1
    # A little variety: the same post gets a stable +-15% nudge that changes every 30 minutes,
    # so the feed feels fresh on each visit but does not reshuffle while you scroll.
    jitter = (zlib.crc32(f"{user_id}:{post.id}:{bucket}".encode()) % 1000) / 1000.0
    return score * (0.85 + 0.30 * jitter)


def _live_section(user_id):
    """Live streams for the feed, people you follow and bigger audiences first."""
    excluded = follow_repository.blocked_user_ids_for(user_id)
    excluded.add(user_id)
    streams = live_stream_repository.list_live_streams(excluded, 50, 0)
    if not streams:
        return None
    counts = participant_repository.audience_count_map([s.id for s in streams])
    followed = follow_repository.following_set(user_id, [s.host_id for s in streams])
    streams.sort(key=lambda s: (s.host_id in followed, counts.get(s.id, 0), s.started_at or s.created_at), reverse=True)
    streams = streams[:MAX_LIVE_IN_FEED]
    return [live_stream_service._stream_dict(s, counts.get(s.id, 0), s.host_id in followed) for s in streams]


def get_feed(user_id, page, per_page):
    """Returns {"items": [...]} where each item is {"type": "post"|"live_section", ...}."""
    blocked = follow_repository.blocked_user_ids_for(user_id)
    since = utcnow() - timedelta(days=FEED_WINDOW_DAYS)
    candidates = post_repository.list_candidate_posts(blocked, since, FEED_CANDIDATE_LIMIT)

    following_ids = follow_repository.following_set(user_id, list({p.user_id for p in candidates}))
    bucket = int(utcnow().timestamp() // 1800)
    ranked = sorted(candidates, key=lambda p: _score_post(p, user_id, following_ids, bucket), reverse=True)

    start = (page - 1) * per_page
    page_posts = ranked[start:start + per_page]
    has_more = len(ranked) > start + per_page

    liked = post_repository.liked_post_ids(user_id, [p.id for p in page_posts])
    items = [{"type": "post", "post": _post_dict(p, user_id, liked, following_ids)} for p in page_posts]

    # The live-stream section sits right after the first post (first page only)
    if page == 1:
        live = _live_section(user_id)
        if live:
            items.insert(min(1, len(items)), {"type": "live_section", "streams": live})

    return {"items": items, "page": page, "per_page": per_page, "has_more": has_more}

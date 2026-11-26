"""Database functions for Home feed posts, post likes and post comments."""
from sqlalchemy.exc import IntegrityError

from extensions import db
from model.model import Post, PostComment, PostImage, PostLike, User


# ---------- Posts ----------
def create_post(user_id, caption):
    post = Post(user_id=user_id, caption=caption)
    db.session.add(post)
    db.session.flush()
    return post


def add_image(post, filename, position):
    image = PostImage(post_id=post.id, filename=filename, position=position)
    db.session.add(image)
    db.session.flush()
    return image


def get_post(post_id):
    return db.session.get(Post, post_id)


def delete_post(post):
    db.session.delete(post)
    db.session.flush()


def list_candidate_posts(excluded_user_ids, since, limit):
    """Recent posts from active users (the feed ranks these in Python)."""
    query = Post.query.join(User, User.id == Post.user_id).filter(
        User.is_active.is_(True), Post.created_at >= since
    )
    if excluded_user_ids:
        query = query.filter(~Post.user_id.in_(list(excluded_user_ids)))
    return query.order_by(Post.id.desc()).limit(limit).all()


def list_user_posts(user_id, limit, offset):
    return (
        Post.query.filter_by(user_id=user_id).order_by(Post.id.desc()).limit(limit).offset(offset).all()
    )


# ---------- Likes ----------
def liked_post_ids(user_id, post_ids):
    """The subset of post_ids that this user liked."""
    if not post_ids:
        return set()
    rows = (
        db.session.query(PostLike.post_id)
        .filter(PostLike.user_id == user_id, PostLike.post_id.in_(post_ids))
        .all()
    )
    return {row[0] for row in rows}


def add_like(post_id, user_id):
    """Returns True if a new like was added, False if it already existed."""
    if PostLike.query.filter_by(post_id=post_id, user_id=user_id).first():
        return False
    try:
        with db.session.begin_nested():
            db.session.add(PostLike(post_id=post_id, user_id=user_id))
            db.session.flush()
    except IntegrityError:  # two taps at the same moment: the other one won
        return False
    Post.query.filter_by(id=post_id).update(
        {"like_count": Post.like_count + 1}, synchronize_session=False
    )
    db.session.flush()
    return True


def remove_like(post_id, user_id):
    """Returns True if a like was removed, False if there was none."""
    removed = PostLike.query.filter_by(post_id=post_id, user_id=user_id).delete(synchronize_session=False)
    if removed:
        Post.query.filter_by(id=post_id).update(
            {"like_count": db.case((Post.like_count > 0, Post.like_count - 1), else_=0)}, synchronize_session=False
        )
    db.session.flush()
    return bool(removed)


# ---------- Comments ----------
def add_comment(post_id, user_id, text):
    comment = PostComment(post_id=post_id, user_id=user_id, text=text)
    db.session.add(comment)
    Post.query.filter_by(id=post_id).update(
        {"comment_count": Post.comment_count + 1}, synchronize_session=False
    )
    db.session.flush()
    return comment


def list_comments(post_id, limit, offset):
    """Newest first."""
    return (
        PostComment.query.filter_by(post_id=post_id)
        .order_by(PostComment.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def get_comment(comment_id):
    return db.session.get(PostComment, comment_id)


def delete_comment(comment):
    Post.query.filter_by(id=comment.post_id).update(
        {"comment_count": db.case((Post.comment_count > 0, Post.comment_count - 1), else_=0)}, synchronize_session=False
    )
    db.session.delete(comment)
    db.session.flush()

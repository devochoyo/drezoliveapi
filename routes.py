"""API endpoints.

Each route does only four things: read the request, validate it, call a service,
and return JSON. All business logic lives in the services folder.
"""
from flask import request, send_from_directory
from flask_jwt_extended import get_jwt_identity, jwt_required

from blueprint import (
    auth_bp,
    follows_bp,
    live_bp,
    messages_bp,
    notifications_bp,
    payouts_bp,
    posts_bp,
    purchases_bp,
    referrals_bp,
    users_bp,
    wallet_bp,
)
from services import (
    app_config_service,
    auth_service,
    coin_service,
    follow_service,
    gift_service,
    live_stream_service,
    message_service,
    notification_service,
    payment_method_service,
    payout_service,
    post_service,
    profile_service,
    purchase_service,
    referral_service,
    report_service,
    user_service,
    wallet_service,
)
from services.api_service import (
    ApiError,
    get_current_user_id,
    get_cursor_pagination,
    get_json_body,
    get_optional_json_body,
    get_pagination,
    require_fields,
    success_response,
    to_positive_int,
)


# ===========================================================================
# AUTH  /api/v1/auth
# ===========================================================================
@auth_bp.route("/register", methods=["POST"])
def auth_register():
    data = get_json_body()
    require_fields(data, ["email", "username", "password", "age"])
    return success_response("Account created successfully.", auth_service.register(data), 201)


@auth_bp.route("/login", methods=["POST"])
def auth_login():
    data = get_json_body()
    require_fields(data, ["email", "password"])
    return success_response("Login successful.", auth_service.login(data["email"], data["password"]))


@auth_bp.route("/refresh", methods=["POST"])
@jwt_required(refresh=True)
def auth_refresh():
    user_id = int(get_jwt_identity())
    return success_response("Token refreshed.", auth_service.refresh_access_token(user_id))


@auth_bp.route("/change-password", methods=["POST"])
@jwt_required()
def auth_change_password():
    data = get_json_body()
    require_fields(data, ["current_password", "new_password"])
    result = auth_service.change_password(get_current_user_id(), data["current_password"], data["new_password"])
    return success_response("Password changed.", result)


@auth_bp.route("/forgot-password", methods=["POST"])
def auth_forgot_password():
    data = get_json_body()
    require_fields(data, ["email"])
    result = auth_service.forgot_password(data["email"])
    return success_response("If that email is registered, a reset code has been sent.", result)


@auth_bp.route("/reset-password", methods=["POST"])
def auth_reset_password():
    data = get_json_body()
    require_fields(data, ["token", "new_password"])
    result = auth_service.reset_password(data["token"], data["new_password"])
    return success_response("Password has been reset. You can now log in.", result)


# ===========================================================================
# USERS AND PROFILES  /api/v1/users
# ===========================================================================
@users_bp.route("/me", methods=["GET"])
@jwt_required()
def users_get_me():
    return success_response("Profile loaded.", profile_service.get_my_profile(get_current_user_id()))


@users_bp.route("/me", methods=["PUT"])
@jwt_required()
def users_update_me():
    data = get_json_body()
    return success_response("Profile updated.", profile_service.update_my_profile(get_current_user_id(), data))


@users_bp.route("/me/avatar", methods=["POST"])
@jwt_required()
def users_upload_avatar():
    # multipart/form-data with one file field named "avatar"
    result = profile_service.upload_my_avatar(get_current_user_id(), request.files.get("avatar"))
    return success_response("Profile picture updated.", result)


@users_bp.route("/avatars/<path:filename>", methods=["GET"])
def users_get_avatar(filename):
    # Public on purpose: Image.network cannot send a token. Names are random.
    response = send_from_directory(profile_service.avatar_folder(), filename)
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


@users_bp.route("", methods=["GET"])
@jwt_required()
def users_list():
    page, per_page = get_pagination()
    result = user_service.list_users(get_current_user_id(), request.args.get("search"), page, per_page)
    return success_response("Users loaded.", result)


@users_bp.route("/blocked", methods=["GET"])
@jwt_required()
def users_list_blocked():
    return success_response("Blocked users loaded.", user_service.list_blocked_users(get_current_user_id()))


@users_bp.route("/<int:user_id>", methods=["GET"])
@jwt_required()
def users_get_public_profile(user_id):
    return success_response("Profile loaded.", profile_service.get_public_profile(user_id, get_current_user_id()))


@users_bp.route("/<int:user_id>/block", methods=["POST"])
@jwt_required()
def users_block(user_id):
    return success_response("User blocked.", user_service.block_user(get_current_user_id(), user_id))


@users_bp.route("/<int:user_id>/block", methods=["DELETE"])
@jwt_required()
def users_unblock(user_id):
    return success_response("User unblocked.", user_service.unblock_user(get_current_user_id(), user_id))


# ===========================================================================
# FOLLOWING  /api/v1/follows
# ===========================================================================
@follows_bp.route("/<int:user_id>", methods=["POST"])
@jwt_required()
def follows_follow(user_id):
    return success_response("Following.", follow_service.follow_user(get_current_user_id(), user_id))


@follows_bp.route("/<int:user_id>", methods=["DELETE"])
@jwt_required()
def follows_unfollow(user_id):
    return success_response("Unfollowed.", follow_service.unfollow_user(get_current_user_id(), user_id))


@follows_bp.route("/followers", methods=["GET"])
@jwt_required()
def follows_list_followers():
    # ?user_id=7 shows another user's followers; without it you get your own
    viewer_id = get_current_user_id()
    owner_id = to_positive_int(request.args["user_id"], "user_id") if request.args.get("user_id") else viewer_id
    page, per_page = get_pagination()
    return success_response("Followers loaded.", follow_service.list_followers(owner_id, viewer_id, page, per_page))


@follows_bp.route("/following", methods=["GET"])
@jwt_required()
def follows_list_following():
    viewer_id = get_current_user_id()
    owner_id = to_positive_int(request.args["user_id"], "user_id") if request.args.get("user_id") else viewer_id
    page, per_page = get_pagination()
    return success_response("Following loaded.", follow_service.list_following(owner_id, viewer_id, page, per_page))


# ===========================================================================
# LIVE STREAMING  /api/v1/live
# ===========================================================================
@live_bp.route("/streams", methods=["POST"])
@jwt_required()
def live_create_stream():
    data = get_optional_json_body()
    result = live_stream_service.create_stream(get_current_user_id(), data.get("title"))
    return success_response("Live stream session created.", result, 201)


@live_bp.route("/streams", methods=["GET"])
@jwt_required()
def live_list_streams():
    page, per_page = get_pagination()
    return success_response("Live streams loaded.", live_stream_service.list_active_streams(get_current_user_id(), page, per_page))


@live_bp.route("/streams/mine/active", methods=["GET"])
@jwt_required()
def live_my_active_stream():
    return success_response("Active stream loaded.", live_stream_service.get_my_active_stream(get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/viewers", methods=["GET"])
@jwt_required()
def live_list_viewers(stream_id):
    return success_response("Viewers loaded.", live_stream_service.list_viewers(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>", methods=["GET"])
@jwt_required()
def live_get_stream(stream_id):
    return success_response("Live stream loaded.", live_stream_service.get_stream_details(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/start", methods=["POST"])
@jwt_required()
def live_start_stream(stream_id):
    return success_response("Live stream started.", live_stream_service.start_stream(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/end", methods=["POST"])
@jwt_required()
def live_end_stream(stream_id):
    return success_response("Live stream ended.", live_stream_service.end_stream(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/join", methods=["POST"])
@jwt_required()
def live_join_stream(stream_id):
    return success_response("Joined live stream.", live_stream_service.join_stream(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/leave", methods=["POST"])
@jwt_required()
def live_leave_stream(stream_id):
    return success_response("Left live stream.", live_stream_service.leave_stream(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/like", methods=["POST"])
@jwt_required()
def live_like_stream(stream_id):
    return success_response("Liked.", live_stream_service.like_stream(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/requests", methods=["POST"])
@jwt_required()
def live_request_to_join(stream_id):
    result = live_stream_service.request_to_join(stream_id, get_current_user_id())
    return success_response("Request sent to the host.", result, 201)


@live_bp.route("/streams/<int:stream_id>/requests", methods=["GET"])
@jwt_required()
def live_list_requests(stream_id):
    return success_response("Requests loaded.", live_stream_service.list_pending_requests(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/requests/<int:request_id>/approve", methods=["POST"])
@jwt_required()
def live_approve_request(stream_id, request_id):
    result = live_stream_service.approve_request(stream_id, request_id, get_current_user_id())
    return success_response("Request approved.", result)


@live_bp.route("/streams/<int:stream_id>/requests/<int:request_id>/reject", methods=["POST"])
@jwt_required()
def live_reject_request(stream_id, request_id):
    result = live_stream_service.reject_request(stream_id, request_id, get_current_user_id())
    return success_response("Request rejected.", result)


@live_bp.route("/streams/<int:stream_id>/overlay", methods=["PUT"])
@jwt_required()
def live_update_overlay(stream_id):
    result = live_stream_service.update_overlay(stream_id, get_current_user_id(), get_json_body())
    return success_response("Text updated.", result)


@live_bp.route("/streams/<int:stream_id>/report", methods=["POST"])
@jwt_required()
def live_report(stream_id):
    data = get_json_body()
    require_fields(data, ["reason", "details"])
    result = report_service.create_report(stream_id, get_current_user_id(), data["reason"], data["details"])
    return success_response("Report sent.", result, 201)


@live_bp.route("/streams/<int:stream_id>/report-user", methods=["POST"])
@jwt_required()
def live_report_user(stream_id):
    data = get_json_body()
    require_fields(data, ["user_id", "reason", "details"])
    result = report_service.create_user_report(
        stream_id, get_current_user_id(), to_positive_int(data["user_id"], "user_id"), data["reason"], data["details"]
    )
    return success_response("Report sent.", result, 201)


@live_bp.route("/streams/<int:stream_id>/block/<int:user_id>", methods=["POST"])
@jwt_required()
def live_block_person(stream_id, user_id):
    result = live_stream_service.block_from_live(stream_id, user_id, get_current_user_id())
    return success_response("User blocked.", result)


@live_bp.route("/streams/<int:stream_id>/featured", methods=["PUT"])
@jwt_required()
def live_set_featured(stream_id):
    data = get_json_body()
    if "user_id" not in data:
        raise ApiError("Missing required field(s): user_id", 400)
    result = live_stream_service.set_featured(stream_id, get_current_user_id(), data["user_id"])
    return success_response("Big picture updated.", result)


@live_bp.route("/streams/<int:stream_id>/my-earnings", methods=["GET"])
@jwt_required()
def live_my_earnings(stream_id):
    return success_response("Earnings loaded.", gift_service.get_my_earnings(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/heartbeat", methods=["POST"])
@jwt_required()
def live_heartbeat(stream_id):
    return success_response("OK.", live_stream_service.heartbeat(stream_id, get_current_user_id()))


@live_bp.route("/streams/<int:stream_id>/invites", methods=["POST"])
@jwt_required()
def live_invite_viewer(stream_id):
    data = get_json_body()
    require_fields(data, ["user_id"])
    target_id = to_positive_int(data["user_id"], "user_id")
    result = live_stream_service.invite_viewer(stream_id, target_id, get_current_user_id())
    return success_response("Invitation sent.", result, 201)


@live_bp.route("/streams/<int:stream_id>/invites/<int:invite_id>/accept", methods=["POST"])
@jwt_required()
def live_accept_invite(stream_id, invite_id):
    result = live_stream_service.accept_invite(stream_id, invite_id, get_current_user_id())
    return success_response("Invitation accepted.", result)


@live_bp.route("/streams/<int:stream_id>/invites/<int:invite_id>/reject", methods=["POST"])
@jwt_required()
def live_reject_invite(stream_id, invite_id):
    result = live_stream_service.reject_invite(stream_id, invite_id, get_current_user_id())
    return success_response("Invitation declined.", result)


@live_bp.route("/streams/<int:stream_id>/participants/<int:user_id>/remove", methods=["POST"])
@jwt_required()
def live_remove_guest(stream_id, user_id):
    result = live_stream_service.remove_guest(stream_id, user_id, get_current_user_id())
    return success_response("Guest removed.", result)


@live_bp.route("/streams/<int:stream_id>/participants/<int:user_id>/mute", methods=["POST"])
@jwt_required()
def live_mute_participant(stream_id, user_id):
    result = live_stream_service.mute_participant(stream_id, user_id, get_current_user_id(), True)
    return success_response("Muted.", result)


@live_bp.route("/streams/<int:stream_id>/participants/<int:user_id>/unmute", methods=["POST"])
@jwt_required()
def live_unmute_participant(stream_id, user_id):
    result = live_stream_service.mute_participant(stream_id, user_id, get_current_user_id(), False)
    return success_response("Unmuted.", result)


@live_bp.route("/streams/<int:stream_id>/mute-all", methods=["POST"])
@jwt_required()
def live_mute_all(stream_id):
    result = live_stream_service.mute_everyone(stream_id, get_current_user_id(), True)
    return success_response("Everyone is muted.", result)


@live_bp.route("/streams/<int:stream_id>/unmute-all", methods=["POST"])
@jwt_required()
def live_unmute_all(stream_id):
    result = live_stream_service.mute_everyone(stream_id, get_current_user_id(), False)
    return success_response("Everyone is unmuted.", result)


# ===========================================================================
# MESSAGING  /api/v1/messages
# ===========================================================================
@messages_bp.route("/send", methods=["POST"])
@jwt_required()
def messages_send():
    data = get_json_body()
    require_fields(data, ["receiver_id", "body"])
    receiver_id = to_positive_int(data["receiver_id"], "receiver_id")
    result = message_service.send_message(get_current_user_id(), receiver_id, data["body"])
    return success_response("Message sent.", result, 201)


@messages_bp.route("/conversations", methods=["GET"])
@jwt_required()
def messages_list_conversations():
    page, per_page = get_pagination()
    return success_response("Conversations loaded.", message_service.list_conversations(get_current_user_id(), page, per_page))


@messages_bp.route("/conversations/<int:conversation_id>/messages", methods=["GET"])
@jwt_required()
def messages_get_messages(conversation_id):
    limit, before_id = get_cursor_pagination()
    result = message_service.get_messages(get_current_user_id(), conversation_id, limit, before_id)
    return success_response("Messages loaded.", result)


@messages_bp.route("/conversations/<int:conversation_id>/read", methods=["POST"])
@jwt_required()
def messages_mark_read(conversation_id):
    result = message_service.mark_conversation_read(get_current_user_id(), conversation_id)
    return success_response("Messages marked as read.", result)


# ===========================================================================
# NOTIFICATIONS  /api/v1/notifications
# ===========================================================================
@notifications_bp.route("", methods=["GET"])
@jwt_required()
def notifications_list():
    page, per_page = get_pagination()
    return success_response("Notifications loaded.", notification_service.list_notifications(get_current_user_id(), page, per_page))


@notifications_bp.route("/<int:notification_id>/read", methods=["POST"])
@jwt_required()
def notifications_mark_read(notification_id):
    result = notification_service.mark_read(get_current_user_id(), notification_id)
    return success_response("Notification marked as read.", {"notification": result})


@notifications_bp.route("/read-all", methods=["POST"])
@jwt_required()
def notifications_mark_all_read():
    return success_response("All notifications marked as read.", notification_service.mark_all_read(get_current_user_id()))


# ===========================================================================
# WALLET  /api/v1/wallet
# ===========================================================================
@wallet_bp.route("", methods=["GET"])
@jwt_required()
def wallet_get_balances():
    return success_response("Wallet loaded.", wallet_service.get_wallet_summary(get_current_user_id()))


@wallet_bp.route("/transactions", methods=["GET"])
@jwt_required()
def wallet_list_transactions():
    page, per_page = get_pagination()
    result = wallet_service.list_transactions(get_current_user_id(), page, per_page, request.args.get("asset"))
    return success_response("Transactions loaded.", result)


@wallet_bp.route("/rates", methods=["GET"])
@jwt_required()
def wallet_get_rates():
    return success_response("Rates loaded.", wallet_service.get_rates())


# ===========================================================================
# PURCHASES AND GIFTS  /api/v1/purchases/...  and  /api/v1/gifts/...
# ===========================================================================
@purchases_bp.route("/app/config", methods=["GET"])
def app_get_config():
    # No sign-in needed: the "new version" prompt must also reach people who are not signed in
    return success_response("Config loaded.", app_config_service.get_public_config())


@purchases_bp.route("/purchases/coin-packages", methods=["GET"])
@jwt_required()
def purchases_list_coin_packages():
    return success_response("Coin packages loaded.", coin_service.list_packages())


@purchases_bp.route("/purchases/coins/verify", methods=["POST"])
@jwt_required()
def purchases_verify_coins():
    data = get_json_body()
    require_fields(data, ["product_id", "purchase_token"])
    result = purchase_service.verify_coin_purchase(get_current_user_id(), data["product_id"], data["purchase_token"])
    message = "Purchase was already processed." if result["duplicate"] else "Purchase verified. Coins added."
    return success_response(message, result)


@purchases_bp.route("/purchases/history", methods=["GET"])
@jwt_required()
def purchases_history():
    page, per_page = get_pagination()
    return success_response("Purchases loaded.", purchase_service.list_purchases(get_current_user_id(), page, per_page))


@purchases_bp.route("/purchases/coins/from-diamonds", methods=["POST"])
@jwt_required()
def purchases_coins_from_diamonds():
    data = get_json_body()
    require_fields(data, ["diamonds"])
    result = coin_service.convert_diamonds(get_current_user_id(), to_positive_int(data["diamonds"], "diamonds"))
    return success_response("Coins added.", result)


@purchases_bp.route("/purchases/gifts", methods=["POST"])
@jwt_required()
def purchases_buy_gifts():
    data = get_json_body()
    require_fields(data, ["item", "quantity", "pay_with"])
    quantity = to_positive_int(data["quantity"], "quantity")
    result = gift_service.buy_gifts(get_current_user_id(), data["item"], quantity, data["pay_with"])
    return success_response("Gifts purchased.", result)


@purchases_bp.route("/gifts/items", methods=["GET"])
@jwt_required()
def gifts_list_items():
    return success_response("Gift items loaded.", gift_service.list_items(get_current_user_id()))


@purchases_bp.route("/gifts/flowers", methods=["POST"])
@jwt_required()
def gifts_send_flowers():
    data = get_json_body()
    require_fields(data, ["stream_id", "recipient_id", "quantity"])
    result = gift_service.send_flowers(
        get_current_user_id(),
        to_positive_int(data["stream_id"], "stream_id"),
        to_positive_int(data["recipient_id"], "recipient_id"),
        to_positive_int(data["quantity"], "quantity"),
        data.get("request_id"),
        data.get("item"),  # optional gift code, e.g. "golden_crown" (default: the flower)
    )
    message = "Gift was already sent." if result["duplicate"] else "Gift sent."
    return success_response(message, result)


# ===========================================================================
# PAYOUTS AND PAYMENT METHODS  /api/v1/payouts
# ===========================================================================
@payouts_bp.route("/summary", methods=["GET"])
@jwt_required()
def payouts_summary():
    return success_response("Payout summary loaded.", payout_service.get_payout_summary(get_current_user_id()))


@payouts_bp.route("/calculate", methods=["GET"])
@jwt_required()
def payouts_calculate():
    if not request.args.get("diamonds"):
        raise ApiError("diamonds is required.", 400)
    diamonds = to_positive_int(request.args["diamonds"], "diamonds")
    return success_response("Value calculated.", payout_service.calculate_value(diamonds, request.args.get("currency")))


@payouts_bp.route("/payment-methods", methods=["GET"])
@jwt_required()
def payouts_list_payment_methods():
    return success_response("Payment methods loaded.", payment_method_service.list_payment_methods(get_current_user_id()))


@payouts_bp.route("/payment-methods", methods=["POST"])
@jwt_required()
def payouts_add_payment_method():
    data = get_json_body()
    require_fields(data, ["country", "currency", "account_name", "bank_name", "account_number"])
    result = payment_method_service.add_payment_method(get_current_user_id(), data)
    return success_response("Payment method added.", result, 201)


@payouts_bp.route("/payment-methods/<int:method_id>", methods=["PUT"])
@jwt_required()
def payouts_update_payment_method(method_id):
    data = get_json_body()
    result = payment_method_service.update_payment_method(get_current_user_id(), method_id, data)
    return success_response("Payment method updated.", result)


@payouts_bp.route("/withdrawals", methods=["POST"])
@jwt_required()
def payouts_request_withdrawal():
    data = get_json_body()
    require_fields(data, ["diamonds", "payment_method_id"])
    result = payout_service.request_withdrawal(
        get_current_user_id(),
        to_positive_int(data["diamonds"], "diamonds"),
        to_positive_int(data["payment_method_id"], "payment_method_id"),
    )
    return success_response("Withdrawal requested.", result, 201)


@payouts_bp.route("/withdrawals", methods=["GET"])
@jwt_required()
def payouts_list_withdrawals():
    page, per_page = get_pagination()
    return success_response("Withdrawals loaded.", payout_service.list_withdrawals(get_current_user_id(), page, per_page))


@payouts_bp.route("/withdrawals/<int:withdrawal_id>", methods=["GET"])
@jwt_required()
def payouts_get_withdrawal(withdrawal_id):
    return success_response("Withdrawal loaded.", payout_service.get_withdrawal(get_current_user_id(), withdrawal_id))


# ===========================================================================
# REFERRALS  /api/v1/referrals
# ===========================================================================
@referrals_bp.route("/summary", methods=["GET"])
@jwt_required()
def referrals_summary():
    return success_response("Referral summary loaded.", referral_service.get_summary(get_current_user_id()))


@referrals_bp.route("", methods=["GET"])
@jwt_required()
def referrals_list():
    page, per_page = get_pagination()
    return success_response("Referrals loaded.", referral_service.list_referrals(get_current_user_id(), page, per_page))


# ===========================================================================
# HOME FEED  /api/v1/posts
# ===========================================================================
@posts_bp.route("/feed", methods=["GET"])
@jwt_required()
def posts_feed():
    page, per_page = get_pagination(default_per_page=10, max_per_page=30)
    return success_response("Feed loaded.", post_service.get_feed(get_current_user_id(), page, per_page))


@posts_bp.route("", methods=["POST"])
@jwt_required()
def posts_create():
    # multipart/form-data: "caption" (text) and "images" (0-10 files).  JSON {"caption": "..."} also works.
    if (request.mimetype or "").startswith("multipart/"):
        caption = request.form.get("caption", "")
        files = request.files.getlist("images")
    else:
        caption = get_optional_json_body().get("caption", "")
        files = []
    return success_response("Post created.", post_service.create_post(get_current_user_id(), caption, files), 201)


@posts_bp.route("/<int:post_id>", methods=["GET"])
@jwt_required()
def posts_get(post_id):
    return success_response("Post loaded.", post_service.get_post(post_id, get_current_user_id()))


@posts_bp.route("/<int:post_id>", methods=["DELETE"])
@jwt_required()
def posts_delete(post_id):
    return success_response("Post deleted.", post_service.delete_post(post_id, get_current_user_id()))


@posts_bp.route("/<int:post_id>/like", methods=["POST"])
@jwt_required()
def posts_like(post_id):
    return success_response("Post liked.", post_service.like_post(post_id, get_current_user_id()))


@posts_bp.route("/<int:post_id>/like", methods=["DELETE"])
@jwt_required()
def posts_unlike(post_id):
    return success_response("Like removed.", post_service.unlike_post(post_id, get_current_user_id()))


@posts_bp.route("/<int:post_id>/comments", methods=["GET"])
@jwt_required()
def posts_comments_list(post_id):
    page, per_page = get_pagination(default_per_page=20, max_per_page=50)
    return success_response(
        "Comments loaded.", post_service.list_comments(post_id, get_current_user_id(), page, per_page)
    )


@posts_bp.route("/<int:post_id>/comments", methods=["POST"])
@jwt_required()
def posts_comments_add(post_id):
    data = get_json_body()
    require_fields(data, ["text"])
    return success_response("Comment added.", post_service.add_comment(post_id, get_current_user_id(), data["text"]), 201)


@posts_bp.route("/<int:post_id>/comments/<int:comment_id>", methods=["DELETE"])
@jwt_required()
def posts_comments_delete(post_id, comment_id):
    return success_response(
        "Comment deleted.", post_service.delete_comment(post_id, comment_id, get_current_user_id())
    )


@posts_bp.route("/images/<path:filename>", methods=["GET"])
def posts_get_image(filename):
    # Public on purpose: Image.network cannot send a token. Names are random.
    response = send_from_directory(post_service.image_folder(), filename)
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response

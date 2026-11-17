"""Google Play coin purchases.

Flow: the app buys a coin product with Google Play Billing, then sends us the
product_id and purchase_token. We ask Google (Android Publisher API, purchases.products.get)
whether the purchase is real. The coin amount comes from OUR coin_packages table,
never from the app. Each purchase_token can be used only once.
"""
import json
import logging
import os

from sqlalchemy.exc import IntegrityError

from extensions import db
from repository import purchase_repository
from services import coin_service, referral_service, wallet_service
from services.api_service import ApiError

logger = logging.getLogger(__name__)

ANDROID_PUBLISHER_SCOPE = "https://www.googleapis.com/auth/androidpublisher"
PURCHASE_STATE_PURCHASED = 0  # Google: 0 = purchased, 1 = canceled, 2 = pending
ACK_STATE_NOT_ACKNOWLEDGED = 0

_play_service = None  # created once and reused


def _get_play_service():
    global _play_service
    package_name = os.environ.get("GOOGLE_PLAY_PACKAGE_NAME")
    key_file = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE")
    key_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not package_name or not (key_file or key_json):
        raise ApiError("Purchase verification is not configured on the server.", 503, "play_not_configured")

    if _play_service is None:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        try:
            scopes = [ANDROID_PUBLISHER_SCOPE]
            if key_json:
                credentials = service_account.Credentials.from_service_account_info(json.loads(key_json), scopes=scopes)
            else:
                credentials = service_account.Credentials.from_service_account_file(key_file, scopes=scopes)
            _play_service = build("androidpublisher", "v3", credentials=credentials, cache_discovery=False)
        except (OSError, ValueError) as error:
            logger.error("Could not load the Google service account: %s", error)
            raise ApiError("Purchase verification is not configured correctly.", 503, "play_not_configured")
    return _play_service, package_name


def _fetch_google_purchase(service, package_name, product_id, purchase_token):
    from googleapiclient.errors import HttpError

    try:
        return (
            service.purchases()
            .products()
            .get(packageName=package_name, productId=product_id, token=purchase_token)
            .execute()
        )
    except HttpError as error:
        if error.resp.status in (400, 404, 410):
            raise ApiError("This purchase could not be verified.", 400, "invalid_purchase")
        logger.error("Google Play API error: %s", error)
        raise ApiError("Could not verify the purchase right now. Please try again.", 502, "play_error")
    except Exception as error:  # network problems, expired credentials...
        logger.error("Google Play request failed: %s", error)
        raise ApiError("Could not verify the purchase right now. Please try again.", 502, "play_error")


def _acknowledge_if_needed(service, package_name, product_id, purchase_token, google_purchase):
    """Google refunds purchases that are not acknowledged within 3 days."""
    if google_purchase.get("acknowledgementState", 0) != ACK_STATE_NOT_ACKNOWLEDGED:
        return
    try:
        service.purchases().products().acknowledge(
            packageName=package_name, productId=product_id, token=purchase_token, body={}
        ).execute()
    except Exception as error:
        logger.warning("Could not acknowledge purchase: %s", error)


def _already_processed(existing, user_id):
    if existing.user_id != user_id:
        raise ApiError("This purchase has already been used.", 409, "purchase_already_used")
    return {
        "purchase": existing.to_dict(),
        "coins_added": 0,
        "duplicate": True,
        "wallet": wallet_service.get_wallet_summary(user_id),
    }


def verify_coin_purchase(user_id, product_id, purchase_token):
    if not isinstance(product_id, str) or not isinstance(purchase_token, str) or not 1 <= len(purchase_token) <= 1024:
        raise ApiError("product_id and purchase_token must be valid strings.", 400)

    package = coin_service.get_active_package(product_id)
    if not package:
        raise ApiError("Unknown product.", 400, "unknown_product")

    existing = purchase_repository.get_purchase_by_token(purchase_token)
    if existing:
        return _already_processed(existing, user_id)

    service, package_name = _get_play_service()
    google_purchase = _fetch_google_purchase(service, package_name, product_id, purchase_token)
    if google_purchase.get("purchaseState") != PURCHASE_STATE_PURCHASED:
        raise ApiError("This purchase is not completed (it is pending or cancelled).", 402, "purchase_not_completed")

    # Lock the wallet(s), then check again - protects against two requests at the same time.
    # When this buyer was referred, the referrer's wallet is locked too (they may get a reward).
    referrer_id = referral_service.get_referrer_id(user_id)
    wallets = wallet_service.lock_wallets([user_id, referrer_id] if referrer_id else [user_id])
    wallet = wallets[user_id]
    existing = purchase_repository.get_purchase_by_token(purchase_token)
    if existing:
        return _already_processed(existing, user_id)

    try:
        reference = wallet_service.new_reference("coin_purchase")
        coin_service.add_coins(wallet, package.coins, "coin_purchase", reference, f"Purchased {package.coins} coins")
        purchase = purchase_repository.create_purchase(
            user_id, product_id, purchase_token, google_purchase.get("orderId"), package.coins
        )
        if referrer_id:
            # Paid by the platform on top of the buyer's coins; only the first purchase earns it
            referral_service.reward_first_purchase(wallets[referrer_id], user_id, purchase)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = purchase_repository.get_purchase_by_token(purchase_token)
        if existing:
            return _already_processed(existing, user_id)
        raise

    _acknowledge_if_needed(service, package_name, product_id, purchase_token, google_purchase)
    return {
        "purchase": purchase.to_dict(),
        "coins_added": package.coins,
        "duplicate": False,
        "wallet": wallet_service.get_wallet_summary(user_id),
    }


def list_purchases(user_id, page, per_page):
    rows = purchase_repository.list_purchases(user_id, per_page, (page - 1) * per_page)
    return {"purchases": [row.to_dict() for row in rows], "page": page, "per_page": per_page}

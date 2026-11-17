"""Saving and updating the bank details used for diamond withdrawals."""
import re

from extensions import db
from repository import payment_method_repository
from services.api_service import ApiError

MAX_PAYMENT_METHODS = 5
SWIFT_PATTERN = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")
ACCOUNT_NUMBER_PATTERN = re.compile(r"^[A-Za-z0-9]{5,34}$")  # also fits IBANs
ROUTING_PATTERN = re.compile(r"^[0-9]{6,12}$")

# Country rules (ISO codes): US banks need a routing number, Nigeria's local
# bank transfers need neither, every other country needs a SWIFT code.
ROUTING_COUNTRIES = {"US"}
DOMESTIC_ONLY_COUNTRIES = {"NG"}


def _clean_fields(raw):
    """Validates the form and returns clean values ready for the database."""
    country = str(raw.get("country") or "").strip().upper()
    currency = str(raw.get("currency") or "").strip().upper()
    account_name = str(raw.get("account_name") or "").strip()
    bank_name = str(raw.get("bank_name") or "").strip()
    account_number = re.sub(r"[\s-]", "", str(raw.get("account_number") or ""))
    swift_code = str(raw.get("swift_code") or "").strip().upper() or None
    routing_number = re.sub(r"[\s-]", "", str(raw.get("routing_number") or "")) or None
    extra_details = raw.get("extra_details")

    if not (len(country) == 2 and country.isalpha()):
        raise ApiError("country must be a 2-letter country code, e.g. NG.", 400)
    if not (len(currency) == 3 and currency.isalpha()):
        raise ApiError("currency must be a 3-letter currency code, e.g. NGN.", 400)
    if not 2 <= len(account_name) <= 120:
        raise ApiError("account_name must be between 2 and 120 characters.", 400)
    if not 2 <= len(bank_name) <= 120:
        raise ApiError("bank_name must be between 2 and 120 characters.", 400)
    if not ACCOUNT_NUMBER_PATTERN.match(account_number):
        raise ApiError("account_number must be 5-34 letters or digits.", 400)
    if swift_code and not SWIFT_PATTERN.match(swift_code):
        raise ApiError("swift_code is not a valid SWIFT/BIC code.", 400)
    if routing_number and not ROUTING_PATTERN.match(routing_number):
        raise ApiError("routing_number must be 6-12 digits.", 400)

    if country in ROUTING_COUNTRIES and not routing_number:
        raise ApiError("routing_number is required for this country.", 400)
    if country not in ROUTING_COUNTRIES and country not in DOMESTIC_ONLY_COUNTRIES and not swift_code:
        raise ApiError("swift_code is required for this country.", 400)

    if extra_details is not None:
        if not isinstance(extra_details, dict) or len(extra_details) > 10:
            raise ApiError("extra_details must be an object with at most 10 entries.", 400)
        for key, value in extra_details.items():
            if not isinstance(value, (str, int, float, bool)) or len(str(key)) > 50 or len(str(value)) > 100:
                raise ApiError("extra_details contains an invalid entry.", 400)

    return {
        "country": country,
        "currency": currency,
        "account_name": account_name,
        "bank_name": bank_name,
        "account_number": account_number,
        "swift_code": swift_code,
        "routing_number": routing_number,
        "extra_details": extra_details,
    }


def list_payment_methods(user_id):
    methods = payment_method_repository.list_payment_methods(user_id)
    return {"payment_methods": [method.to_dict() for method in methods]}


def add_payment_method(user_id, data):
    fields = _clean_fields(data)
    existing_count = payment_method_repository.count_payment_methods(user_id)
    if existing_count >= MAX_PAYMENT_METHODS:
        raise ApiError(f"You can save at most {MAX_PAYMENT_METHODS} payment methods.", 400)

    # The first method is the default; later ones only if the user asks
    is_default = existing_count == 0 or data.get("is_default") is True
    if is_default:
        payment_method_repository.clear_default(user_id)
    method = payment_method_repository.create_payment_method(user_id, fields, is_default)
    db.session.commit()
    return {"payment_method": method.to_dict()}


def update_payment_method(user_id, method_id, data):
    method = payment_method_repository.get_payment_method(method_id)
    if not method or method.user_id != user_id:  # ownership check
        raise ApiError("Payment method not found.", 404)

    # Start from the saved values and apply only what the app sent
    merged = {
        "country": method.country,
        "currency": method.currency,
        "account_name": method.account_name,
        "bank_name": method.bank_name,
        "account_number": method.account_number,
        "swift_code": method.swift_code,
        "routing_number": method.routing_number,
        "extra_details": method.extra_details,
    }
    for name in merged:
        if name in data:
            merged[name] = data[name]
    fields = _clean_fields(merged)

    make_default = None
    if data.get("is_default") is True:
        payment_method_repository.clear_default(user_id)
        make_default = True
    payment_method_repository.update_payment_method(method, fields, make_default)
    db.session.commit()
    return {"payment_method": method.to_dict()}

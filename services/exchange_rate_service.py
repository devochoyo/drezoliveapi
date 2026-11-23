"""Live currency conversion for payouts, for every currency a user may withdraw in.

Rates come from the free ExchangeRate-API open endpoint (no API key needed). The provider
updates once a day and asks for at most one request per hour, so the rates are kept in memory
for 6 hours. If the provider cannot be reached, the last good rates keep being used, and a
failed refresh is retried after 15 minutes. If there are no rates at all, callers get None
and simply show no local-currency amount.

The provider requires attribution wherever its rates are shown:
"Rates By Exchange Rate API" -> https://www.exchangerate-api.com
"""
import logging
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import requests

from model.model import iso

logger = logging.getLogger(__name__)

RATES_URL = "https://open.er-api.com/v6/latest/USD"
ATTRIBUTION_URL = "https://www.exchangerate-api.com"
CACHE_SECONDS = 6 * 60 * 60
RETRY_AFTER_FAILURE_SECONDS = 15 * 60
REQUEST_TIMEOUT_SECONDS = 5

# One worker process (see README), so a lock plus a dict is all the cache we need
_lock = threading.Lock()
_state = {"rates": None, "fetched_at": 0.0, "provider_updated": None, "last_attempt": 0.0}


def _download():
    response = requests.get(RATES_URL, timeout=REQUEST_TIMEOUT_SECONDS, headers={"Accept": "application/json"})
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or data.get("result") != "success" or not isinstance(data.get("rates"), dict):
        raise ValueError("unexpected response from the exchange-rate provider")

    rates = {}
    for code, value in data["rates"].items():
        if not isinstance(code, str) or len(code) != 3:
            continue
        try:
            rate = Decimal(str(value))
        except InvalidOperation:
            continue
        if rate.is_finite() and rate > 0:
            rates[code.upper()] = rate
    if "USD" not in rates or len(rates) < 20:  # a sanity check: a healthy answer has 150+ currencies
        raise ValueError("the exchange-rate provider returned too few currencies")
    return rates, data.get("time_last_update_unix")


def _refresh_if_needed():
    """Call with _lock held. The lock is held during the (5 second at most) download on purpose,
    so many requests arriving at once cause ONE download instead of many."""
    now = time.time()
    if _state["rates"] is not None and now - _state["fetched_at"] < CACHE_SECONDS:
        return
    failed_recently = _state["last_attempt"] > _state["fetched_at"] and now - _state["last_attempt"] < RETRY_AFTER_FAILURE_SECONDS
    if failed_recently:
        return
    _state["last_attempt"] = now
    try:
        rates, provider_updated = _download()
    except Exception as error:  # never let a rate problem break a withdrawal
        logger.warning("Could not refresh the exchange rates: %s", error)
        return
    _state["rates"] = rates
    _state["fetched_at"] = now
    _state["provider_updated"] = provider_updated


def get_rate(currency):
    """Units of `currency` per 1 USD (a Decimal), or None for USD, an unknown currency or no rates."""
    code = str(currency or "").strip().upper()
    if not code or code == "USD":
        return None
    with _lock:
        _refresh_if_needed()
        rates = _state["rates"]
    return rates.get(code) if rates else None


def get_status():
    """For the admin dashboard: are live rates working, and how fresh are they?"""
    with _lock:
        _refresh_if_needed()
        rates = _state["rates"]
        provider_updated = _state["provider_updated"]
    updated_at = None
    if provider_updated:
        try:
            updated_at = iso(datetime.fromtimestamp(int(provider_updated), timezone.utc).replace(tzinfo=None))
        except (TypeError, ValueError, OverflowError, OSError):
            updated_at = None
    return {
        "available": bool(rates),
        "currencies": len(rates) if rates else 0,
        "provider_updated_at": updated_at,
        "attribution_url": ATTRIBUTION_URL,
    }

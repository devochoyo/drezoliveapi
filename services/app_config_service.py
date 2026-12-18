"""Settings every phone reads: the "new version available" prompt and the live screen layouts.

The admin changes them on the dashboard (App update and Layouts pages); the app asks for them
when it opens, every few minutes while it is open, and when it opens a live.
"""
import json
from urllib.parse import urlparse

from extensions import db
from repository import wallet_repository
from services.api_service import ApiError

MAX_URL_LENGTH = 500
MAX_BUILD_NUMBER = 100_000_000

# Layout choices per number of people on stage (host included). The first one is the default.
# The app draws them (lib/widget/common_widgets.dart, LiveStageGrid); keep the two lists in step.
LAYOUT_CHOICES = {
    2: ("side", "pip"),                  # side by side | host full, guest small in a corner
    3: ("column", "top", "equal"),       # host left + guests stacked | host on top | equal pictures
}
for _count in range(4, 10):
    LAYOUT_CHOICES[_count] = ("host_grid", "equal")  # host left + 2-column grid | equal grid


def _stored_layouts():
    raw = wallet_repository.get_setting("stage_layouts") or ""
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def get_layouts():
    stored = _stored_layouts()
    layouts = {}
    for count, choices in LAYOUT_CHOICES.items():
        value = stored.get(str(count))
        layouts[str(count)] = value if value in choices else choices[0]
    return layouts


def get_update():
    return {
        "enabled": (wallet_repository.get_setting("update_enabled") or "0") == "1",
        "url": wallet_repository.get_setting("update_url") or "",
        "version": int(wallet_repository.get_setting("update_version") or 0),
    }


def get_public_config():
    update = get_update()
    # Hide the link and number from phones when the prompt is off
    return {"update": update if update["enabled"] else {"enabled": False, "url": "", "version": 0},
            "layouts": get_layouts()}


# --- Admin ---------------------------------------------------------------------
def admin_get_layouts():
    return {"layouts": get_layouts(), "choices": {str(c): list(v) for c, v in LAYOUT_CHOICES.items()}}


def admin_update_layouts(data):
    values = data.get("layouts")
    if not isinstance(values, dict) or not values:
        raise ApiError("Send the layouts you want to change.", 400)
    current = get_layouts()
    for raw_count, choice in values.items():
        try:
            count = int(raw_count)
        except (TypeError, ValueError):
            raise ApiError(f"Unknown number of people: {raw_count}", 400)
        if count not in LAYOUT_CHOICES:
            raise ApiError(f"Unknown number of people: {raw_count}", 400)
        if choice not in LAYOUT_CHOICES[count]:
            raise ApiError(f"This layout is not available for {count} people.", 400)
        current[str(count)] = choice
    wallet_repository.set_setting("stage_layouts", json.dumps(current))
    db.session.commit()
    return admin_get_layouts()


def admin_get_update():
    return get_update()


def admin_update_update(data):
    update = get_update()
    if "url" in data:
        url = str(data["url"] or "").strip()
        parsed = urlparse(url)
        if url and (parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > MAX_URL_LENGTH):
            raise ApiError("Enter a full web link, for example the Play Store page of the app.", 400)
        update["url"] = url
    if "version" in data:
        version = data["version"]
        if isinstance(version, bool) or not isinstance(version, int) or not 0 <= version <= MAX_BUILD_NUMBER:
            raise ApiError("The newest version number must be a whole number.", 400)
        update["version"] = version
    if "enabled" in data:
        if not isinstance(data["enabled"], bool):
            raise ApiError("enabled must be true or false.", 400)
        update["enabled"] = data["enabled"]
    if update["enabled"] and not update["url"]:
        raise ApiError("Paste the Play Store link before turning the update prompt on.", 400, "url_required")
    if update["enabled"] and update["version"] < 1:
        raise ApiError("Enter the newest version number before turning the update prompt on.", 400, "version_required")
    wallet_repository.set_setting("update_enabled", "1" if update["enabled"] else "0")
    wallet_repository.set_setting("update_url", update["url"])
    wallet_repository.set_setting("update_version", str(update["version"]))
    db.session.commit()
    return update

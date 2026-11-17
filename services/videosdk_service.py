"""Everything that talks to VideoSDK lives in this file.

Based on the official VideoSDK docs (https://docs.videosdk.live):
  * Tokens are JWTs signed with HS256 using your API secret. The token goes in the
    "Authorization" header with NO "Bearer" prefix.
  * POST /v2/rooms                         -> creates a room, returns "roomId"
  * POST /v2/rooms/deactivate              -> body {"roomId"}, closes the room for good
  * POST /v2/sessions/participants/remove  -> body {"roomId", "participantId"}
The API secret never leaves the server. The mobile app only receives short-lived
participant tokens created by generate_client_token().
"""
import logging
import os
import time

import jwt  # PyJWT
import requests

VIDEOSDK_API_URL = "https://api.videosdk.live/v2"
REQUEST_TIMEOUT_SECONDS = 15
SERVER_TOKEN_SECONDS = 5 * 60  # server-to-server tokens are used immediately
CLIENT_TOKEN_SECONDS = 6 * 60 * 60  # participant tokens last for a long stream

logger = logging.getLogger(__name__)


class VideoSdkError(Exception):
    """Raised when VideoSDK is not configured or an API call fails."""


def _get_credentials():
    api_key = os.environ.get("VIDEOSDK_API_KEY")
    secret = os.environ.get("VIDEOSDK_SECRET")
    if not api_key or not secret:
        raise VideoSdkError("VIDEOSDK_API_KEY and VIDEOSDK_SECRET are not set.")
    return api_key, secret


def _sign_token(payload, lifetime_seconds):
    api_key, secret = _get_credentials()
    now = int(time.time())
    claims = {"apikey": api_key, "iat": now, "exp": now + lifetime_seconds}
    claims.update(payload)
    return jwt.encode(claims, secret, algorithm="HS256")


def _server_token():
    """Token for our own calls to the VideoSDK REST API (v2 access only)."""
    return _sign_token(
        {"version": 2, "roles": ["crawler"], "permissions": ["allow_join"]},
        SERVER_TOKEN_SECONDS,
    )


def generate_client_token(room_id, participant_id, is_host=False):
    """Token given to the mobile app so it can join ONE room as ONE participant.

    The host also gets "allow_mod" (permission to moderate other participants).
    """
    permissions = ["allow_join", "allow_mod"] if is_host else ["allow_join"]
    return _sign_token(
        {
            "version": 2,
            "roles": ["rtc"],
            "roomId": room_id,
            "participantId": str(participant_id),
            "permissions": permissions,
        },
        CLIENT_TOKEN_SECONDS,
    )


def _post(path, body):
    headers = {"Authorization": _server_token(), "Content-Type": "application/json"}
    try:
        response = requests.post(
            VIDEOSDK_API_URL + path, json=body, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS
        )
    except requests.RequestException as error:
        logger.error("VideoSDK request to %s failed: %s", path, error)
        raise VideoSdkError("Could not reach VideoSDK.")
    if response.status_code >= 400:
        logger.error("VideoSDK %s returned %s: %s", path, response.status_code, response.text[:300])
        raise VideoSdkError(f"VideoSDK returned status {response.status_code}.")
    try:
        return response.json()
    except ValueError:
        return {}


def create_room():
    """Creates a VideoSDK room and returns its roomId."""
    data = _post("/rooms", {})
    room_id = data.get("roomId")
    if not room_id:
        raise VideoSdkError("VideoSDK did not return a roomId.")
    return room_id


def deactivate_room(room_id):
    _post("/rooms/deactivate", {"roomId": room_id})


def remove_participant(room_id, participant_id):
    """Kicks a participant out of the live session."""
    _post("/sessions/participants/remove", {"roomId": room_id, "participantId": str(participant_id)})

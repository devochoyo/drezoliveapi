"""Rules for the text box a host shows on top of the live video.

The app applies the same rules (lib/service/phone_filter.dart); keep the two in step.
"""
import re
import unicodedata

from services.api_service import ApiError

MAX_OVERLAY_LENGTH = 100
PHONE_DIGITS = 7  # this many digits in a row (ignoring spaces and symbols) counts as a phone number

_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


def contains_phone_number(text):
    """True for "08031234567", "+234 803-123-4567", "0 8 0 3 ..." or "zero eight zero three ..."."""
    value = unicodedata.normalize("NFKD", text).lower()
    value = re.sub("[a-z]+", lambda m: _NUMBER_WORDS.get(m.group(0), m.group(0)), value)
    value = re.sub(r"(?<=\d)o|o(?=\d)", "0", value)  # the letter o typed in place of a zero
    run = 0
    for char in value:
        if char.isdecimal():
            run += 1
            if run >= PHONE_DIGITS:
                return True
        elif char.isalpha():
            run = 0
    return False


def clean_text(raw):
    if not isinstance(raw, str):
        raise ApiError("text must be text.", 400)
    text = " ".join(raw.split())  # one paragraph, so the box stays small
    if len(text) > MAX_OVERLAY_LENGTH:
        raise ApiError(f"The text can have at most {MAX_OVERLAY_LENGTH} characters.", 400)
    if contains_phone_number(text):
        raise ApiError("Phone numbers are not allowed.", 400, "phone_not_allowed")
    return text

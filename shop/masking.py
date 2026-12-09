"""
Data masking utilities (Student 1 - Application & Authentication Security).

Mask sensitive values before they appear in logs, admin screens or API
responses, so personal data is never exposed in plain text. Secrets
(passwords, tokens) are dropped entirely; personal data (email, phone, card,
coupon) is shown masked so it stays useful without revealing the full value.
"""
import re

# Keys whose values must be dropped entirely (never shown, even masked).
_DROP_KEYS = ("password", "passwd", "token", "secret", "authorization",
              "api_key", "cvv")

# Keys whose values are personal data: shown masked, not dropped.
_MASK_KEYS = {
    "email": "mask_email",
    "phone": "mask_phone",
    "card_number": "mask_card",
    "card": "mask_card",
    "coupon_code": "mask_coupon",
    "coupon": "mask_coupon",
}


def mask_value(value):
    """Generic mask: keep only the first and last character."""
    value = str(value or "")
    if len(value) <= 2:
        return "***"
    return value[0] + "*" * (len(value) - 2) + value[-1]


def mask_email(value):
    value = str(value or "")
    if "@" not in value:
        return mask_value(value)
    local, _, domain = value.partition("@")
    name, _, tld = domain.rpartition(".")
    masked_local = (local[0] + "***") if local else "***"
    masked_name = (name[0] + "***") if name else "***"
    return f"{masked_local}@{masked_name}.{tld}" if tld else f"{masked_local}@{masked_name}"


def mask_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) < 4:
        return "***"
    return "*" * (len(digits) - 4) + digits[-4:]


def mask_card(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) < 4:
        return "***"
    return "**** **** **** " + digits[-4:]


def mask_coupon(value):
    value = str(value or "")
    if len(value) <= 4:
        return "***"
    return value[:2] + "*" * (len(value) - 4) + value[-2:]


_MASKERS = {
    "mask_email": mask_email,
    "mask_phone": mask_phone,
    "mask_card": mask_card,
    "mask_coupon": mask_coupon,
}


def redact_mapping(data):
    """Drop secret keys and mask personal-data keys in a dict (used in logs)."""
    clean = {}
    for key, value in data.items():
        low = str(key).lower()
        if any(s in low for s in _DROP_KEYS):
            clean[key] = "***"
            continue
        masker_name = None
        for mask_key, fn_name in _MASK_KEYS.items():
            if mask_key in low:
                masker_name = fn_name
                break
        clean[key] = _MASKERS[masker_name](value) if masker_name else value
    return clean

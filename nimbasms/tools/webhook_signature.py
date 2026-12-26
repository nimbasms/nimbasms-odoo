import hashlib
import hmac
import time

TOLERANCE_SECONDS = 300


def is_signed(secret, timestamp, signature, body, now=None):
    """Nimba SMS signs ``<timestamp>.<raw body>`` with the webhook secret."""
    if not secret or not signature or not (timestamp or '').isdecimal():
        return False
    if abs((now or time.time()) - int(timestamp)) > TOLERANCE_SECONDS:
        return False
    expected = 'sha256=' + hmac.new(
        secret.encode(), timestamp.encode() + b'.' + body, hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(signature.encode(), expected.encode())


def is_shared_secret(secret, provided):
    """URLs registered with ``?secret=``, for accounts without signatures."""
    return bool(secret and provided) and hmac.compare_digest(
        provided.encode(), secret.encode(),
    )

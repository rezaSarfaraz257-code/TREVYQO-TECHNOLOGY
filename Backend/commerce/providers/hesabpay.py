import base64
import os
import base64
import os
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime


class HesabPayError(Exception):
    """Base exception for safe, non-secret HesabPay integration failures."""


class HesabPayConfigurationError(HesabPayError):
    pass


class HesabPayUnavailable(HesabPayError):
    pass


class HesabPayRejected(HesabPayError):
    pass


class HesabPayProtocolError(HesabPayError):
    pass


@dataclass(frozen=True)
class PaymentSession:
    session_id: str
    checkout_url: str
    expires_at: object


def _api_key():
    key = getattr(settings, "HESABPAY_API_KEY", "").strip()
    if not key:
        raise HesabPayConfigurationError("HesabPay API key is not configured.")
    return key


def _validated_api_base_url():
    value = getattr(settings, "HESABPAY_API_URL", "")
    if not isinstance(value, str) or not value or len(value) > 512:
        raise HesabPayConfigurationError("HesabPay API endpoint is invalid.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise HesabPayConfigurationError("HesabPay API endpoint is invalid.") from exc
    host = (parsed.hostname or "").lower()
    # These are the documented merchant API origins. A suffix check would also
    # trust arbitrary, potentially untrusted subdomains and send the API key there.
    allowed_hosts = {"api-sandbox.hesab.com", "api.hesab.com"}
    if (
        parsed.scheme != "https"
        or host not in allowed_hosts
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise HesabPayConfigurationError(
            "HesabPay API endpoint must match a documented HTTPS merchant API host."
        )
    return f"https://{host}"


def _request(method, path, payload=None):
    base_url = _validated_api_base_url()
    headers = {
        "Authorization": f"API-KEY {_api_key()}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    try:
        response = httpx.request(
            method,
            f"{base_url}{path}",
            headers=headers,
            json=payload,
            timeout=getattr(settings, "HESABPAY_TIMEOUT_SECONDS", 10),
            # Never follow provider redirects with the merchant API key attached.
            follow_redirects=False,
        )
    except httpx.RequestError as exc:
        raise HesabPayUnavailable("HesabPay did not return a confirmed response.") from exc

    # Only a direct 2xx response can carry a trusted provider result. In
    # particular, a redirect body containing {"success": true} must never
    # satisfy webhook signature verification.
    if response.status_code >= 500:
        raise HesabPayUnavailable("HesabPay is temporarily unavailable.")
    if response.status_code >= 400:
        raise HesabPayRejected("HesabPay rejected the request.")
    if not 200 <= response.status_code < 300:
        raise HesabPayProtocolError("HesabPay returned an unexpected redirect or status.")

    try:
        data = response.json()
    except ValueError as exc:
        raise HesabPayProtocolError("HesabPay returned an invalid response.") from exc

    if not isinstance(data, dict):
        raise HesabPayProtocolError("HesabPay returned an unexpected response.")
    return data


def _decimal_json_number(value):
    # JSON numeric serialization at the provider boundary; internal money stays integer minor units.
    return float(value) if value != value.to_integral_value() else int(value)


def _validated_checkout_url(value):
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise HesabPayProtocolError("HesabPay returned an invalid checkout URL.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise HesabPayProtocolError("HesabPay returned a malformed checkout URL.") from exc
    host = (parsed.hostname or "").lower()
    # The provider documents a single checkout origin. Do not trust every
    # subdomain of hesab.com: a sibling host must never receive a customer.
    if (
        parsed.scheme != "https"
        or host != "checkout.hesab.com"
        or parsed.username
        or parsed.password
        or port not in (None, 443)
        or parsed.fragment
    ):
        raise HesabPayProtocolError("HesabPay returned an untrusted checkout URL.")
    return value


def _validated_return_url(value):
    if not value:
        return ""
    if not isinstance(value, str) or len(value) > 200:
        raise HesabPayConfigurationError("HesabPay redirect URL is invalid.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise HesabPayConfigurationError("HesabPay redirect URL is invalid.") from exc
    allowed_schemes = {"https"} if settings.HESABPAY_ENVIRONMENT == "production" else {"https", "http"}
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme not in allowed_schemes
        or not host
        or parsed.username
        or parsed.password
        or (settings.HESABPAY_ENVIRONMENT == "production" and port not in (None, 443))
        or parsed.fragment
    ):
        raise HesabPayConfigurationError("HesabPay redirect URL must use a valid secure URL.")
    if settings.HESABPAY_ENVIRONMENT == "production":
        verified_domain = getattr(settings, "HESABPAY_VERIFIED_DOMAIN", "").strip().lower()
        if not verified_domain or not (
            host == verified_domain or host.endswith("." + verified_domain)
        ):
            raise HesabPayConfigurationError(
                "Production redirect host must match the HesabPay-verified merchant domain."
            )
    return value


def create_payment_session(attempt, order):
    amount = Decimal(attempt.amount_minor_units) / Decimal(100)
    if amount <= 0 or amount > Decimal("999999.99"):
        raise HesabPayRejected("Order amount is outside HesabPay's supported range.")

    payload = {
        "user_id": str(attempt.id),
        "items": [
            {
                "id": str(order.id),
                "name": order.item_title[:500],
                "price": _decimal_json_number(amount),
            }
        ],
    }
    email = getattr(order.buyer, "email", "")
    if email:
        payload["email"] = email[:254]

    success_url = _validated_return_url(getattr(settings, "HESABPAY_SUCCESS_URL", "").strip())
    failure_url = _validated_return_url(getattr(settings, "HESABPAY_FAILURE_URL", "").strip())
    if success_url:
        payload["redirect_success_url"] = success_url
    if failure_url:
        payload["redirect_failure_url"] = failure_url

    data = _request("POST", "/api/v1/payment/create-session", payload)
    if data.get("success") is not True:
        raise HesabPayRejected("HesabPay did not create the payment session.")

    raw_session_id = data.get("session_id")
    try:
        session_id = str(UUID(str(raw_session_id)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HesabPayProtocolError("HesabPay returned an invalid session identifier.") from exc

    checkout_url = _validated_checkout_url(data.get("url"))
    expires_at = parse_datetime(data.get("expires_at", ""))
    if expires_at is None:
        expires_at = timezone.now() + timedelta(minutes=15)
    elif timezone.is_naive(expires_at):
        expires_at = timezone.make_aware(expires_at, timezone=timezone.get_current_timezone())

    return PaymentSession(
        session_id=session_id,
        checkout_url=checkout_url,
        expires_at=expires_at,
    )


def verify_webhook_signature(signature, timestamp):
    if not isinstance(signature, str) or not signature or len(signature) > 2048:
        return False
    if not isinstance(timestamp, str) or not timestamp.isdecimal() or len(timestamp) > 20:
        return False
    data = _request(
        "POST",
        "/api/v1/hesab/webhooks/verify-signature",
        {"signature": signature, "timestamp": timestamp},
    )
    return data.get("success") is True


def get_transaction_detail(transaction_id):
    """Read a transaction from the authenticated merchant account for manual reconciliation."""
    if not isinstance(transaction_id, str) or not transaction_id or len(transaction_id) > 128:
        raise HesabPayProtocolError("HesabPay transaction identifier is invalid.")
    encoded_id = quote(transaction_id, safe="")
    data = _request("GET", f"/api/v1/hesab/get/transaction-detail/{encoded_id}")
    if data.get("success") is not True:
        raise HesabPayRejected("HesabPay did not find an accessible transaction.")
    details = data.get("data")
    if not isinstance(details, dict):
        raise HesabPayProtocolError("HesabPay transaction response is incomplete.")
    returned_id = details.get("hesab_transaction_id")
    if not isinstance(returned_id, str) or returned_id != transaction_id:
        raise HesabPayProtocolError("HesabPay transaction identifier did not match the request.")
    return details



def encrypt_receiver_pin(pin):
    """Encrypt a receiver PIN using HesabPay's documented AES-256-CBC format."""
    if not isinstance(pin, str) or not pin.isascii() or not pin.isdigit() or not 4 <= len(pin) <= 32:
        raise HesabPayConfigurationError("Receiver wallet PIN must contain 4 to 32 ASCII digits.")
    api_key = _api_key()
    key = api_key.encode("utf-8")[:32].ljust(32, b"\\0")
    iv = os.urandom(16)
    padder = padding.PKCS7(algorithms.AES.block_size).padder()
    padded = padder.update(pin.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(iv + ciphertext).decode("ascii")


def refund_transaction(transaction_id, receiver_pin):
    if not isinstance(transaction_id, str) or not transaction_id or len(transaction_id) > 128:
        raise HesabPayProtocolError("HesabPay transaction identifier is invalid.")
    encrypted_pin = encrypt_receiver_pin(receiver_pin)
    data = _request(
        "POST",
        "/api/v1/hesab/refund/transaction",
        {
            "hesab_transaction_id": transaction_id,
            "pin": encrypted_pin,
        },
    )
    success = data.get("success")
    status_code = data.get("status_code")
    refund_id = data.get("transaction_id")
    if success is False:
        raise HesabPayRejected("HesabPay rejected the refund request.")
    if (
        success is not True
        or isinstance(status_code, bool)
        or status_code != 10
        or not isinstance(refund_id, str)
        or not refund_id
        or len(refund_id) > 128
    ):
        # The provider may have executed the refund even if its response cannot
        # be interpreted. The caller must persist an unknown outcome, never retry.
        raise HesabPayProtocolError("HesabPay refund result could not be confirmed.")
    return {
        "transaction_id": refund_id,
        "message": str(data.get("message") or "Refund successful")[:240],
    }



def encrypt_receiver_pin(pin):
    """Encrypt a receiver PIN using HesabPay's documented AES-256-CBC format."""
    if not isinstance(pin, str) or not pin.isascii() or not pin.isdigit() or not 4 <= len(pin) <= 32:
        raise HesabPayConfigurationError("Receiver wallet PIN must contain 4 to 32 ASCII digits.")
    key = _api_key().encode("utf-8")[:32].ljust(32, b"\\0")
    iv = os.urandom(16)
    padder = padding.PKCS7(algorithms.AES.block_size).padder()
    padded = padder.update(pin.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(iv + ciphertext).decode("ascii")


def refund_transaction(transaction_id, receiver_pin):
    if not isinstance(transaction_id, str) or not transaction_id or len(transaction_id) > 128:
        raise HesabPayProtocolError("HesabPay transaction identifier is invalid.")
    encrypted_pin = encrypt_receiver_pin(receiver_pin)
    data = _request("POST", "/api/v1/hesab/refund/transaction", {
        "hesab_transaction_id": transaction_id,
        "pin": encrypted_pin,
    })
    if data.get("success") is False:
        raise HesabPayRejected("HesabPay rejected the refund request.")
    status_code = data.get("status_code")
    refund_id = data.get("transaction_id")
    if (
        data.get("success") is not True
        or isinstance(status_code, bool)
        or status_code != 10
        or not isinstance(refund_id, str)
        or not refund_id
        or len(refund_id) > 128
    ):
        raise HesabPayProtocolError("HesabPay refund result could not be confirmed.")
    return {
        "transaction_id": refund_id,
        "message": str(data.get("message") or "Refund successful")[:240],
    }

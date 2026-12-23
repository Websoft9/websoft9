import hmac
from typing import Mapping, Optional

from fastapi import Depends, Header

from src.core.config import ConfigManager
from src.services.product_auth import ProductAuthService, get_product_session_token

INTERNAL_REQUEST_HEADER = "x-websoft9-internal-request"
INTERNAL_REQUEST_SECRET_HEADER = "x-websoft9-internal-secret"
API_KEY_HEADER = "x-api-key"


def has_valid_internal_gateway_auth(headers: Mapping[str, str], expected_secret: Optional[str]) -> bool:
    if not expected_secret:
        return False

    internal_marker = headers.get(INTERNAL_REQUEST_HEADER)
    internal_secret = headers.get(INTERNAL_REQUEST_SECRET_HEADER)
    if internal_marker != "1" or not internal_secret:
        return False

    return hmac.compare_digest(str(internal_secret), str(expected_secret))


def has_valid_api_key(candidate: Optional[str]) -> bool:
    if not candidate:
        return False
    try:
        expected = ConfigManager().get_value("api_key", "key")
    except Exception:
        return False
    if not expected:
        return False
    return hmac.compare_digest(str(candidate), str(expected))


def require_operator_session(
    session_token: Optional[str] = Depends(get_product_session_token),
    x_api_key: Optional[str] = Header(default=None, alias=API_KEY_HEADER),
) -> None:
    """Require an authenticated operator session, or a valid service API key.

    Programmatic service calls keep using ``x-api-key``; interactive console
    requests use the product session cookie. The gateway strips ``x-api-key``
    before forwarding, so browser traffic can only pass with a session.
    """
    if has_valid_api_key(x_api_key):
        return
    auth_service = ProductAuthService()
    if not auth_service.is_enabled():
        return
    auth_service._require_authenticated_operator(session_token)

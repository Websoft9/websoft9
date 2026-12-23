import json
import re


class CustomException(Exception):
    """
    Custom Exception

    Attributes:
        status_code (int): HTTP status code,default is 500
        message (str): Error message,default is "Internal Server Error"
        details (str): Error details,default is "Internal Server Error"
    """

    def __init__(
        self,
        status_code: int = 500,
        message: str = "Internal Server Error",
        details: str = "Internal Server Error",
        code: str | None = None,
    ):
        self.status_code = status_code
        self.message = message
        self.details = details
        self.code = code


_DISK_FULL_PATTERN = re.compile(
    r"no space left on device|database or disk is full|disk quota exceeded|"
    r"insufficient disk space|not enough space|\benospc\b",
    re.IGNORECASE,
)


def is_disk_full_error(details: str | None) -> bool:
    return bool(details and _DISK_FULL_PATTERN.search(details))


def extract_remote_error_details(response_text: str | None, fallback: str = "Internal Server Error") -> str:
    message = (response_text or "").strip()
    if not message:
        return fallback
    try:
        payload = json.loads(message)
    except (TypeError, ValueError):
        return message
    if isinstance(payload, dict):
        for key in ("details", "message", "err"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        error_value = payload.get("error")
        if isinstance(error_value, dict):
            nested = error_value.get("message")
            if isinstance(nested, str) and nested.strip():
                return nested.strip()
        if isinstance(error_value, str) and error_value.strip():
            return error_value.strip()
    return message


def remote_service_error(
    response_text: str | None,
    *,
    status_code: int = 500,
    message: str = "Internal Server Error",
) -> CustomException:
    details = extract_remote_error_details(response_text)
    if is_disk_full_error(details):
        return CustomException(
            status_code=507,
            message="Insufficient Storage",
            details="Insufficient disk space. Free up disk space and try again.",
            code="DISK_FULL",
        )
    return CustomException(status_code=status_code, message=message, details=details)

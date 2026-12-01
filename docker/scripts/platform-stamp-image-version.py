import json
import os
from pathlib import Path

from src.services.product_runtime_state import (
    initialize_product_runtime_state,
    read_release_version_file,
)

version_path = Path("/websoft9/version.json")
payload = read_release_version_file(version_path)

version = (os.environ.get("WEBSOFT9_PRODUCT_VERSION") or str(payload.get("version") or "")).strip()
appstore_channel = (os.environ.get("WEBSOFT9_APPSTORE_CHANNEL") or "release").strip().lower()
channel = (os.environ.get("WEBSOFT9_PRODUCT_CHANNEL") or appstore_channel).strip().lower()

if not version:
    raise SystemExit("WEBSOFT9_PRODUCT_VERSION is required for product image builds")

if appstore_channel not in {"release", "dev"}:
    raise SystemExit(f"Unsupported WEBSOFT9_APPSTORE_CHANNEL: {appstore_channel}")
if channel not in {"release", "dev"}:
    raise SystemExit(f"Unsupported WEBSOFT9_PRODUCT_CHANNEL: {channel}")

payload["version"] = version
payload["channel"] = channel
version_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

initialize_product_runtime_state()
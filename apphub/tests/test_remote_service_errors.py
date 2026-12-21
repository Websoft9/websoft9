import json
from types import SimpleNamespace

import pytest

from src.core.exception import CustomException, is_disk_full_error, remote_service_error
from src.services.gitea_manager import GiteaManager


@pytest.mark.parametrize(
    "message",
    [
        "no space left on device",
        "database or disk is full",
        "disk quota exceeded",
        "OSError: [Errno 28] ENOSPC",
    ],
)
def test_disk_full_messages_are_recognized(message):
    assert is_disk_full_error(message) is True
    error = remote_service_error(json.dumps({"message": message}))
    assert error.status_code == 507
    assert error.code == "DISK_FULL"


def test_non_disk_remote_errors_keep_original_details():
    error = remote_service_error(
        json.dumps({"details": "container is paused"}),
        status_code=400,
        message="Invalid Request",
    )

    assert error.status_code == 400
    assert error.message == "Invalid Request"
    assert error.details == "container is paused"
    assert error.code is None


def test_gitea_remove_repo_reports_disk_full():
    manager = GiteaManager.__new__(GiteaManager)
    manager.gitea = SimpleNamespace(
        remove_repo=lambda _name: SimpleNamespace(
            status_code=500,
            text=json.dumps({"message": "database or disk is full"}),
        )
    )

    with pytest.raises(CustomException) as error:
        manager.remove_repo("demo")

    assert error.value.status_code == 507
    assert error.value.code == "DISK_FULL"

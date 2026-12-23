import json
import os
import re
import shutil
import time
from typing import Optional

from src.core.exception import CustomException, remote_service_error
from src.core.logger import logger
from src.external.portainer_api import PortainerAPI
from src.services.git_url_resolver import normalize_runtime_git_url


def _extract_portainer_error_message(response_text: str) -> str:
    message = response_text or ""
    if not message:
        return "Portainer returned an empty error response"
    try:
        response_details = json.loads(message)
    except json.JSONDecodeError:
        return message
    if isinstance(response_details, dict):
        return response_details.get('details') or response_details.get('message') or response_details.get('err') or message
    return message


class PortainerManager:
    """
    Portainer Manager

    Attributes:
        portainer (PortainerAPI): Portainer API

    Methods:
        get_local_endpoint_id(): Get local endpoint id
        check_endpoint_exists(endpoint_id): Check endpoint exists
        check_stack_exists(stack_name, endpoint_id): Check stack exists
        create_stack_from_repository(stack_name, endpoint_id,repositoryURL,user_name,user_password): Create stack from repository
        get_stacks(endpoint_id): Get stacks
        get_stack_by_id(stack_id): Get stack by id
        get_stack_by_name(stack_name, endpoint_id): Get stack by name
        remove_stack(stack_id, endpoint_id): Remove stack by id
        remove_stack_and_volumes(stack_id, endpoint_id): Remove stack and volumes by id
        get_volumes_by_stack_name(stack_name, endpoint_id): Get volumes by stack name
        remove_volume(volume_names, endpoint_id): Remove volume by name
    """

    def __init__(self):
        try:
            self.portainer = PortainerAPI()
        except Exception as e:
            logger.error(f"Init Portainer API Error:{e}")
            raise CustomException() from e

    _compose_workdir_pattern = re.compile(
        rf"({re.escape(os.getenv('WEBSOFT9_DATA_ROOT', '/opt/websoft9/data').rstrip('/'))}/portainer/compose/\d+|/data/portainer/compose/\d+)"
    )

    def _extract_compose_workdir(self, message: Optional[str]) -> Optional[str]:
        if not message:
            return None
        match = self._compose_workdir_pattern.search(message)
        if match is None:
            return None
        return match.group(1)

    def cleanup_compose_workdir(self, workdir: Optional[str]) -> bool:
        if not workdir or not os.path.isdir(workdir):
            return False
        shutil.rmtree(workdir, ignore_errors=True)
        logger.warning(f"Removed stale Portainer compose workspace: {workdir}")
        return True

    def get_local_endpoint_id(self):
        """
        Get local endpoint id: the endpoint id of the local docker engine
        if there are multiple local endpoints, return the one with the smallest id

        Returns:
            str: local endpoint id
        """
        # get all endpoints
        response = self.portainer.get_endpoints()
        if response.status_code == 200:
            endpoints = response.json()
            local_endpoint = None
            for endpoint in endpoints:
                # find the local endpoint
                if endpoint["URL"] == "unix:///var/run/docker.sock":
                    if local_endpoint is None:  # if there is only one local endpoint, return it
                        local_endpoint = endpoint
                    elif (
                        endpoint["Id"] < local_endpoint["Id"]
                    ):  # if there are multiple local endpoints, return the one with the smallest id
                        local_endpoint = endpoint
            if local_endpoint is not None:
                return local_endpoint["Id"]
            else:
                logger.error("Get local endpoint id error: Local endpoint is not exist")
                raise CustomException(status_code=400, message="Invalid Request", details="Local endpoint is not exist")
        else:
            logger.error(f"Get local endpoint id error: {response.status_code}:{response.text}")
            raise CustomException()

    def check_endpoint_exists(self, endpoint_id: int):
        """
        Check endpoint exists

        Args:
            endpoint_id (int): endpoint id

        Returns:
            bool: endpoint exists or not
        """
        response = self.portainer.get_endpoint_by_id(endpoint_id)
        if response.status_code == 200:
            return True
        elif response.status_code == 404:
            return False
        else:
            logger.error(f"Check endpoint:{endpoint_id} exists error: {response.status_code}:{response.text}")
            raise CustomException()

    def check_stack_exists(self, stack_name: str, endpoint_id: int | None):
        """
        Check stack exists

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id

        Returns:
            bool: stack exists or not
        """
        # get all stacks
        response = self.portainer.get_stacks(endpoint_id)
        if response.status_code == 200:
            stacks = response.json()
            return any(stack["Name"] == stack_name for stack in stacks)
        else:
            logger.error(f"Check stack:{stack_name} exists error: {response.status_code}:{response.text}")
            raise CustomException()

    def create_stack_from_repository(
        self, stack_name: str, endpoint_id: int, repositoryURL: str, user_name: str, user_password: str
    ):
        response = self.portainer.create_stack_standlone_repository(
            stack_name, endpoint_id, repositoryURL, user_name, user_password
        )
        if response.status_code == 200:
            return response.json()

        raw_message = response.text
        message = _extract_portainer_error_message(raw_message)

        if message and " is a directory" in message:
            workdir = self._extract_compose_workdir(message)
            if self.cleanup_compose_workdir(workdir):
                logger.warning(f"Retrying stack creation for {stack_name} after cleaning stale Portainer workspace {workdir}")
                retry_response = self.portainer.create_stack_standlone_repository(
                    stack_name,
                    endpoint_id,
                    repositoryURL,
                    user_name,
                    user_password,
                )
                if retry_response.status_code == 200:
                    return retry_response.json()
                raw_message = retry_response.text
                message = _extract_portainer_error_message(raw_message)
                response = retry_response

        logger.error(f"Create stack:{stack_name} from repository:{repositoryURL} error: {response.status_code}:{raw_message}")
        raise CustomException(status_code=400, message="Invalid Request", details=message)

    # def redeploy_stack(self, stack_id: int, endpoint_id: int,pull_image:bool,user_name:str,user_password:str):
    #     response = self.portainer.redeploy_stack(stack_id, endpoint_id,pull_image,user_name,user_password)
    #     if response.status_code == 200:
    #         return response.json()
    #     else:
    #         message = response.text
    #         if message:
    #             try:
    #                 response_details = json.loads(message)
    #                 message = response_details.get('details', 'unknown error')
    #             except json.JSONDecodeError:
    #                 pass
    #         logger.error(f"Redeploy stack:{stack_id} error: {response.status_code}:{response.text}")
    #         raise CustomException(
    #             status_code=400,
    #             message="Invalid Request",
    #             details=message
    #         )

    def redeploy_stack(self, stack_id: int, endpoint_id: int, pull_image: bool, user_name: str, user_password: str):
        try:
            response = self.portainer.redeploy_stack(stack_id, endpoint_id, pull_image, user_name, user_password)
            # 检查状态码
            if response.status_code == 200:
                return
            # 根据状态码处理异常
            logger.error(f"Redeploy stack: {stack_id} error: {response.status_code}: {response.text}")

            # 提取 Portainer 返回的真实错误详情
            message = response.text
            if message:
                try:
                    response_details = json.loads(message)
                    message = response_details.get('details', response_details.get('message', message))
                except json.JSONDecodeError:
                    pass

            raise CustomException(status_code=400, message="Invalid Request", details=message)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Redeploy stack: {stack_id} error: {e}")
            raise CustomException(status_code=400, message="Invalid Request", details=f"{e}") from e

    def get_stacks(self, endpoint_id: int):
        """
        Get stacks

        Args:
            endpoint_id (int): endpoint id

        Returns:
            list: stack list
        """
        response = self.portainer.get_stacks(endpoint_id)
        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"Get stacks from endpoint:{endpoint_id} error: {response.status_code}:{response.text}")
            raise CustomException()

    def get_stack_by_id(self, stack_id: int):
        """
        Get stack by id

        Args:
            stack_id (int): stack id

        Returns:
            dict: stack info
        """
        response = self.portainer.get_stack_by_id(stack_id)
        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"Get stack by id:{stack_id} error: {response.status_code}:{response.text}")
            raise CustomException()

    def get_stack_by_name(self, stack_name: str, endpoint_id: int):
        """
        Get stack by name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id

        Returns:
            dict: stack info
        """
        response = self.portainer.get_stacks(endpoint_id)
        if response.status_code == 200:
            stacks = response.json()
            for stack in stacks:
                if stack["Name"] == stack_name:
                    return stack
            return None
        else:
            logger.error(f"Get stack by name:{stack_name} error: {response.status_code}:{response.text}")
            raise CustomException()

    def update_stack_git_config(
        self,
        stack_id: int,
        endpoint_id: int,
        repository_url: str,
        repository_reference_name: str,
        config_file_path: str,
        repository_authentication: bool,
        repository_username: str,
        repository_password: str,
        tls_skip_verify: bool,
        env: Optional[list] = None,
        additional_files: Optional[list] = None,
        prune: bool = False,
    ):
        response = self.portainer.update_stack_git(
            stack_id,
            endpoint_id,
            repository_url,
            repository_reference_name,
            config_file_path,
            repository_authentication,
            repository_username,
            repository_password,
            tls_skip_verify,
            env=env,
            additionalFiles=additional_files,
            prune=prune,
        )
        if response.status_code == 200:
            return response.json()

        message = _extract_portainer_error_message(response.text)
        logger.error(f"Update stack git config:{stack_id} error: {response.status_code}:{response.text}")
        raise CustomException(
            status_code=400,
            message="Invalid Request",
            details=message,
        )

    def rewrite_legacy_stack_git_settings(self, endpoint_id: int):
        stacks = self.get_stacks(endpoint_id)
        matched = 0
        updated = 0
        skipped = 0

        for stack in stacks:
            git_config = stack.get("GitConfig") or {}
            repository_url = (git_config.get("URL") or "").strip()
            if not repository_url:
                skipped += 1
                continue

            normalized_url = normalize_runtime_git_url(repository_url)
            if normalized_url == repository_url:
                skipped += 1
                continue

            matched += 1
            auth = git_config.get("Authentication") or {}

            self.update_stack_git_config(
                stack_id=stack["Id"],
                endpoint_id=endpoint_id,
                repository_url=normalized_url,
                repository_reference_name=git_config.get("ReferenceName") or "",
                config_file_path=git_config.get("ConfigFilePath") or stack.get("EntryPoint") or "docker-compose.yml",
                repository_authentication=bool(auth),
                repository_username=auth.get("Username") or "",
                repository_password=auth.get("Password") or "",
                tls_skip_verify=bool(git_config.get("TLSSkipVerify")),
                env=stack.get("Env") or [],
                additional_files=stack.get("AdditionalFiles") or [],
                prune=bool((stack.get("Option") or {}).get("Prune")),
            )
            logger.info(
                f"Rewrote migrated stack Git settings for {stack.get('Name')} from {repository_url} to {normalized_url}"
            )
            updated += 1

        return {
            "matched": matched,
            "updated": updated,
            "skipped": skipped,
            "total": len(stacks),
        }

    def remove_stack(self, stack_id: int, endpoint_id: int):
        """
        Remove stack by id

        Args:
            stack_id (int): stack id
            endpoint_id (int): endpoint id
        """
        response = self.portainer.remove_stack(stack_id, endpoint_id)
        if response.status_code != 204:
            logger.error(f"Remove stack:{stack_id} error: {response.status_code}:{response.text}")
            raise remote_service_error(response.text)

    def remove_vloumes(self, stack_name: str, endpoint_id: int):
        """
        Remove volumes by stack name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id
        """
        volumes = self.get_volumes_by_stack_name(stack_name, endpoint_id, True)
        if volumes is not None:
            volume_names = []
            for volume in volumes:
                volume_names.append(volume["Name"])
            self.remove_volume(volume_names, endpoint_id)

    def remove_stack_and_volumes(self, stack_id: int, endpoint_id: int):
        """
        Remove stack and volumes by id

        Args:
            stack_id (int): stack id
            endpoint_id (int): endpoint id
        """
        # get stack name
        stack_name = self.get_stack_by_id(stack_id).get("Name")

        # remove stack
        response = self.portainer.remove_stack(stack_id, endpoint_id)
        if response.status_code != 204:
            logger.error(f"Remove stack:{stack_id} error: {response.status_code}:{response.text}")
            raise remote_service_error(response.text)

        # remove volumes
        try:
            if stack_name is not None:
                volumes = self.get_volumes_by_stack_name(stack_name, endpoint_id, True)
                volume_names = []
                for volume in volumes:
                    volume_names.append(volume["Name"])

                if len(volume_names) > 0:
                    self.remove_volume(volume_names, endpoint_id)
        except CustomException:
            # 卷清理失败时保留原始状态码与详情,否则调用方只能看到“未知错误”
            raise
        except Exception as exc:
            logger.error(f"Remove volumes for stack:{stack_id} error: {exc}")
            raise CustomException() from exc

    def get_volumes_by_stack_name(self, stack_name: str, endpoint_id: int, dangling: bool):
        """
        Get volumes by stack name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id
            dangling (bool): the volume is dangling or not

        Returns:
            dict: volumes info
        """
        response = self.portainer.get_volumes(endpoint_id, dangling)
        if response.status_code == 200:
            try:
                volumes = response.json().get("Volumes", [])
                # volumes_info = [volume for volume in volumes if volume.get("Labels", {}).get("com.docker.compose.project") == stack_name]
                volumes_info = [
                    volume
                    for volume in volumes
                    if (
                        isinstance(volume, dict)
                        and volume.get("Labels")
                        and volume.get("Labels", {}).get("com.docker.compose.project") == stack_name
                    )
                ]
            except Exception as e:
                logger.error(f"Get volumes by stack name:{stack_name} error: {e}")
                raise CustomException() from e
            return volumes_info
        else:
            logger.error(f"Get volumes by stack name:{stack_name} error: {response.status_code}:{response.text}")
            raise CustomException()

    def get_volumes(self, endpoint_id: int, dangling: bool):
        """
        Get all volumes from an endpoint.

        Args:
            endpoint_id (int): endpoint id
            dangling (bool): whether to query dangling volumes only

        Returns:
            list: volume list
        """
        response = self.portainer.get_volumes(endpoint_id, dangling)
        if response.status_code == 200:
            return response.json().get("Volumes", [])
        logger.error(f"Get volumes from endpoint:{endpoint_id} error: {response.status_code}:{response.text}")
        raise CustomException()

    def remove_volume(self, volume_names: list, endpoint_id: int):
        """
        Remove volume by name

        Args:
            volume_names (list): volume name list
            endpoint_id (int): endpoint id
        """
        for volume_name in volume_names:
            response = self.portainer.remove_volume_by_name(endpoint_id, volume_name)
            if response.status_code != 204:
                # 带上 Portainer 的原因,否则调用方只能看到 "Internal Server Error"
                message = _extract_portainer_error_message(response.text)
                logger.error(f"Remove volume:{volume_name} error: {response.status_code}:{message}")
                raise remote_service_error(response.text, status_code=400, message="Invalid Request")

    def up_stack(self, stack_id: int, endpoint_id: int):
        """
        Up stack by id

        Args:
            stack_id (int): stack id
            endpoint_id (int): endpoint id
        """
        response = self.portainer.up_stack(stack_id, endpoint_id)
        if response.status_code == 409:
            raise CustomException(400, "Invalid Request", "The app is already running")
        elif response.status_code != 200:
            logger.error(f"Up stack:{stack_id} error: {response.status_code}:{response.text}")
            raise remote_service_error(response.text)

    def down_stack(self, stack_id: int, endpoint_id: int):
        """
        Down stack by id

        Args:
            stack_id (int): stack id
            endpoint_id (int): endpoint id
        """
        response = self.portainer.down_stack(stack_id, endpoint_id)
        if response.status_code == 400:
            raise CustomException(400, "Invalid Request", "The app is already uninstalled")
        elif response.status_code != 200:
            logger.error(f"Down stack:{stack_id} error: {response.status_code}:{response.text}")
            raise remote_service_error(response.text)

    def stop_stack(self, stack_name: str, endpoint_id: int):
        """
        Stop stack by name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id
        """
        containers_response = self.portainer.get_containers_by_stackName(endpoint_id, stack_name)
        if containers_response.status_code == 200:
            containers = containers_response.json()
            for container in containers:
                container_id = container.get("Id")
                stop_response = self.portainer.stop_container(endpoint_id, container_id)
                if stop_response.status_code in {304, 404}:
                    continue
                elif stop_response.status_code != 204:
                    message = _extract_portainer_error_message(stop_response.text)
                    logger.error(f"Stop container:{container_id} error: {stop_response.status_code}:{message}")
                    raise remote_service_error(stop_response.text, status_code=400, message="Invalid Request")
        else:
            logger.error(
                f"Get containers by stack name:{stack_name} error: {containers_response.status_code}:{containers_response.text}"
            )
            raise remote_service_error(containers_response.text)

    def start_stack(self, stack_name: str, endpoint_id: int):
        """
        Start stack by name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id
        """
        containers_response = self.portainer.get_containers_by_stackName(endpoint_id, stack_name)
        if containers_response.status_code == 200:
            containers = containers_response.json()
            for container in containers:
                container_id = container.get("Id")
                start_response = self.portainer.start_container(endpoint_id, container_id)
                if start_response.status_code in {304, 404}:
                    continue
                elif start_response.status_code != 204:
                    message = _extract_portainer_error_message(start_response.text)
                    logger.error(f"Start container:{container_id} error: {start_response.status_code}:{message}")
                    raise remote_service_error(start_response.text, status_code=400, message="Invalid Request")
        else:
            logger.error(
                f"Get containers by stack name:{stack_name} error: {containers_response.status_code}:{containers_response.text}"
            )
            raise remote_service_error(containers_response.text)

    def restart_stack(self, stack_name: str, endpoint_id: int):
        """
        Restart stack by name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id
        """
        containers_response = self.portainer.get_containers_by_stackName(endpoint_id, stack_name)
        if containers_response.status_code == 200:
            containers = containers_response.json()
            for container in containers:
                container_id = container.get("Id")
                restart_response = self.portainer.restart_container(endpoint_id, container_id)
                # 与 start/stop 保持一致:304(容器未变化)与 404(容器已不存在)不当作失败。
                if restart_response.status_code in {304, 404}:
                    continue
                if restart_response.status_code != 204:
                    message = _extract_portainer_error_message(restart_response.text)
                    logger.error(f"Restart container:{container_id} error: {restart_response.status_code}:{message}")
                    raise remote_service_error(restart_response.text, status_code=400, message="Invalid Request")
        else:
            logger.error(
                f"Get containers by stack name:{stack_name} error: {containers_response.status_code}:{containers_response.text}"
            )
            raise remote_service_error(containers_response.text)

    def get_containers(self, endpoint_id: int):
        """
        Get containers

        Args:
            endpoint_id (int): endpoint id

        Returns:
            list: containers info
        """
        response = self.portainer.get_containers(endpoint_id)
        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"Get containers from endpoint:{endpoint_id} error: {response.status_code}:{response.text}")
            raise CustomException()

    def get_containers_by_stack_name(self, stack_name: str, endpoint_id: int):
        """
        Get containers by stack name

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id

        Returns:
            list: containers info
        """
        response = self.portainer.get_containers_by_stackName(endpoint_id, stack_name)
        if response.status_code == 200:
            return response.json()
        else:
            logger.error(f"Get containers by stack name:{stack_name} error: {response.status_code}:{response.text}")
            raise CustomException()

    def wait_for_stack_containers(self, stack_name: str, endpoint_id: int, timeout_seconds: int = 120, poll_interval: int = 3):
        """
        Wait for containers to appear for a newly created stack.

        Args:
            stack_name (str): stack name
            endpoint_id (int): endpoint id
            timeout_seconds (int): max wait time
            poll_interval (int): polling interval in seconds

        Returns:
            list: containers info, empty when timeout expires without containers
        """
        deadline = time.monotonic() + max(timeout_seconds, 0)
        while True:
            containers = self.get_containers_by_stack_name(stack_name, endpoint_id)
            if containers:
                return containers
            if time.monotonic() >= deadline:
                return []
            time.sleep(max(poll_interval, 1))

    def get_container_stats(self, endpoint_id: int, container_id: str) -> dict:
        response = self.portainer.get_container_stats(endpoint_id, container_id)
        if response.status_code == 404:
            raise CustomException(
                404, "Container Not Found", f"Container '{container_id}' does not exist on endpoint {endpoint_id}"
            )
        if response.status_code != 200:
            raise CustomException(
                503, "Container Stats Unavailable", f"Unable to read container stats (HTTP {response.status_code})"
            )
        payload = response.json()
        if not isinstance(payload, dict):
            raise CustomException(503, "Container Stats Unavailable", "Docker returned an invalid stats response")
        return payload

    def get_container_by_id(self, endpoint_id: int, container_id: str):
        """
        Get container by id

        Args:
            endpoint_id (int): endpoint id
            container_id (str): container id

        Returns:
            dict: container info
        """
        response = self.portainer.get_container_by_id(endpoint_id, container_id)
        if response.status_code == 200:
            return response.json()
        if response.status_code == 404:
            # 与 get_container_stats 保持一致:不存在的容器是 404,不是服务器错误。
            raise CustomException(
                404, "Container Not Found", f"Container '{container_id}' does not exist on endpoint {endpoint_id}"
            )
        logger.error(f"Get container by id:{container_id} error: {response.status_code}:{response.text}")
        raise CustomException()

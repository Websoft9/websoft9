import ipaddress
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import jwt
import keyring

from src.core.exception import CustomException, is_disk_full_error, remote_service_error
from src.core.logger import logger
from src.external.nginx_proxy_manager_api import NginxProxyManagerAPI
from src.services.integration_credentials import IntegrationCredentialProvider


class ProxyManager:
    """
    This class is used to manage proxy hosts

    Attributes:
        nginx (NginxProxyManagerAPI): The Nginx Proxy Manager API instance

    Methods:
        check_proxy_host_exists: Check proxy host is exist
        create_proxy_by_app: Create a proxy host
        update_proxy_by_app: Update a proxy host
        get_proxy_host_by_app: Get proxy host by app
        remove_proxy_host_by_app: Remove proxy host by app
        remove_proxy_host_by_id: Remove proxy host by id
        get_proxy_hosts: Get proxy hosts
        get_proxy_host_by_id: Get proxy host by id
    """

    def __init__(self):
        """
        Initialize the ProxyManager instance.

        Args:
            app_name (str): The name of the app
        """
        try:
            self.nginx = NginxProxyManagerAPI()
            self._set_nginx_token()
        except Exception as e:
            logger.error(f"Init Nginx Proxy Manager API Error:{e}")
            raise CustomException() from e

    def _set_nginx_token(self):
        """
        Get Nginx Proxy Manager's Token From Keyring, if the token is expired or not got from keyring, get a new one and set it to keyring
        """
        service_name = "nginx_proxy_manager"
        token_name = "user_token"

        # Try to get token from keyring
        try:
            jwt_token = keyring.get_password(service_name, token_name)
        except Exception:
            jwt_token = None

        # if the token is got from keyring, parse it
        if jwt_token is not None:
            try:
                decoded_jwt = jwt.decode(jwt_token, options={"verify_signature": False})
                exp_timestamp = decoded_jwt['exp']

                # if the token is not expired, return it
                if int(exp_timestamp) - int(time.time()) > 3600:
                    self.nginx.set_token(jwt_token)
                    return
            except Exception as e:
                logger.warning(f"Decode Nginx Proxy Manager's Token Error:{e}")

        # if the token is expired or not got from keyring, get a new one
        try:
            credential_provider = IntegrationCredentialProvider()
            credentials = credential_provider.get_npm_credentials()
            if credential_provider.sync_npm_credentials(credentials):
                logger.warning(
                    "Nginx Proxy Manager credential drift detected; runtime user profile was synchronized from stored credential source"
                )
            userName = credentials.username
            userPwd = credentials.password
        except Exception as e:
            logger.error(f"Get Nginx Proxy Manager's UserName and UserPwd Error:{e}")
            raise CustomException() from e

        nginx_tokens = self.nginx.get_token(userName, userPwd)
        if nginx_tokens.status_code in {401, 403} and credential_provider.sync_npm_credentials(credentials):
            logger.warning(
                "Nginx Proxy Manager authentication recovered after synchronizing stored credentials into the runtime database"
            )
            nginx_tokens = self.nginx.get_token(userName, userPwd)

        if nginx_tokens.status_code == 200:
            nginx_tokens = nginx_tokens.json()
            jwt_token = nginx_tokens.get("token")
            self.nginx.set_token(jwt_token)
            # set new token to keyring
            try:
                keyring.set_password(service_name, token_name, jwt_token)
            except Exception as e:
                logger.warning(f"Set Nginx Proxy Manager's Token To Keyring Error:{e}")
        else:
            details = "Nginx Proxy Manager authentication failed"
            try:
                payload = nginx_tokens.json()
                details = payload.get("message") or payload.get("error", {}).get("message") or details
            except Exception:
                if getattr(nginx_tokens, "text", ""):
                    details = nginx_tokens.text
            raise CustomException(status_code=500, message="Internal Server Error", details=details)

    def _handler_nginx_error(self, response):
        """
        Handler Nginx Proxy Manager API Error

        Args:
            response (Response): Response
        """
        response_text = response.text or ""
        logger.access(f"Nginx error handler called with status: {response.status_code}")
        logger.access(f"Nginx error response text: {response_text}")

        details = "Unknown Error"
        try:
            response_dict = json.loads(response_text) if response_text else {}
        except json.JSONDecodeError:
            response_dict = {}

        if isinstance(response_dict, dict):
            error_dict = response_dict.get("error", {})
            if isinstance(error_dict, dict):
                details = error_dict.get("message") or details
            details = response_dict.get("message") or details

        if details == "Unknown Error" and response_text.strip():
            details = response_text.strip()

        logger.access(f"Extracted error details: {details}")

        if is_disk_full_error(details):
            raise remote_service_error(details)

        if response.status_code >= 500:
            logger.error(f"Nginx Proxy Manager API Error:{response.status_code}:{details}")
            raise CustomException(
                status_code=500,
                message="Internal Server Error",
                details=details,
            )

        raise CustomException(
            status_code=400,
            message="Invalid Request",
            details=details,
        )

    _WEBSoft9_META_KEY = "websoft9"
    _PRIMARY_DOMAIN_META_KEY = "primary_domain"

    @classmethod
    def primary_domain_from_host(cls, proxy_host: dict | None) -> str | None:
        if not isinstance(proxy_host, dict):
            return None
        meta = proxy_host.get("meta")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except (TypeError, ValueError):
                meta = None
        if not isinstance(meta, dict):
            return None
        namespace = meta.get(cls._WEBSoft9_META_KEY)
        if not isinstance(namespace, dict):
            return None
        domain = namespace.get(cls._PRIMARY_DOMAIN_META_KEY)
        if not isinstance(domain, str) or not domain.strip():
            return None
        domain = domain.strip()
        return domain if domain in (proxy_host.get("domain_names") or []) else None

    def _update_proxy_meta(self, proxy_id: int, mutate) -> dict | None:
        req_json = self.get_proxy_host_by_id(proxy_id)
        if req_json is None:
            raise CustomException(status_code=404, message="Invalid Request", details=f"Proxy host:{proxy_id} not found")
        meta = req_json.get("meta")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except (TypeError, ValueError):
                meta = {}
        meta = dict(meta) if isinstance(meta, dict) else {}
        namespace = meta.get(self._WEBSoft9_META_KEY)
        namespace = dict(namespace) if isinstance(namespace, dict) else {}
        mutate(namespace)
        if namespace:
            meta[self._WEBSoft9_META_KEY] = namespace
        else:
            meta.pop(self._WEBSoft9_META_KEY, None)
        req_json["meta"] = meta
        for key in (
            "id",
            "created_on",
            "modified_on",
            "owner_user_id",
            "enabled",
            "certificate",
            "owner",
            "access_list",
            "use_default_location",
            "ipv6",
        ):
            req_json.pop(key, None)
        response = self.nginx.update_proxy_host(proxy_id=proxy_id, json=req_json)
        if response.status_code == 200:
            payload = response.json()
            return payload if isinstance(payload, dict) else None
        self._handler_nginx_error(response)
        return None

    def set_primary_domain(self, proxy_id: int, domain: str) -> dict | None:
        return self._update_proxy_meta(
            proxy_id,
            lambda namespace: namespace.__setitem__(self._PRIMARY_DOMAIN_META_KEY, domain.strip()),
        )

    def clear_primary_domain(self, proxy_id: int) -> dict | None:
        return self._update_proxy_meta(proxy_id, lambda namespace: namespace.pop(self._PRIMARY_DOMAIN_META_KEY, None))

    @staticmethod
    def to_proxy_host_response(proxy_host: dict | None):
        if proxy_host is None:
            return None

        certificate = proxy_host.get("certificate") or {}
        certificate_name = certificate.get("nice_name")
        if certificate_name is None:
            domain_names = certificate.get("domain_names") or []
            if domain_names:
                certificate_name = ", ".join(domain_names)

        return {
            "proxy_id": proxy_host.get("proxy_id") or proxy_host.get("id"),
            "domain_names": proxy_host.get("domain_names", []),
            "enabled": proxy_host.get("enabled", True),
            "certificate_id": proxy_host.get("certificate_id") or certificate.get("id"),
            "certificate_name": certificate_name,
            "ssl_forced": bool(proxy_host.get("ssl_forced")),
        }

    def check_proxy_host_exists(self, domain_names: list[str], exclude_proxy_id: int | None = None):
        """
        Check proxy host is exist

        Args:
            domain_names (list[str]): Domain names

        Returns:
            bool: True if proxy host is exist, False if proxy host is not exist, raise exception if error
        """
        response = self.nginx.get_proxy_hosts()
        try:
            if response.status_code == 200:
                proxy_hosts = response.json()
                requested_domains = {
                    domain.strip().lower() for domain in domain_names if isinstance(domain, str) and domain.strip()
                }
                matching_domains = []
                for proxy_host in proxy_hosts:
                    if exclude_proxy_id is not None and proxy_host.get("id") == exclude_proxy_id:
                        continue
                    existing_domains = {
                        domain.strip().lower()
                        for domain in (proxy_host.get("domain_names", []) or [])
                        if isinstance(domain, str) and domain.strip()
                    }
                    duplicated = sorted(requested_domains & existing_domains)
                    matching_domains += duplicated

                if matching_domains:
                    raise CustomException(
                        status_code=400, message="Invalid Request", details=f"{sorted(set(matching_domains))} already used"
                    )
            else:
                self._handler_nginx_error(response)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Check proxy host:{domain_names} exists error:{e}")
            raise CustomException() from e

    def create_proxy_by_app(
        self,
        domain_names: list[str],
        forward_host: str,
        forward_port: int,
        advanced_config: str = "",
        forward_scheme: str = "http",
        certificate_id: int | None = None,
        ssl_forced: bool = False,
    ):
        """
        Create a proxy host

        Args:
            domain_names (list[str]): Domain names
            forward_host (str): Forward host
            forward_port (int): Forward port
            advanced_config (str, optional): Advanced config. Defaults to "".
            forward_scheme (str, optional): Forward scheme. Defaults to "http".

        Returns:
            dict: Proxy host
        """
        response = self.nginx.create_proxy_host(
            domain_names=domain_names,
            forward_scheme=forward_scheme,
            forward_host=forward_host,
            forward_port=forward_port,
            advanced_config=advanced_config,
            certificate_id=certificate_id,
            ssl_forced=ssl_forced,
        )
        if response.status_code != 201:
            self._handler_nginx_error(response)
        else:
            return response.json()

    def update_proxy_by_app(
        self, proxy_id: int, domain_names: list[str], certificate_id: int | None = None, ssl_forced: bool | None = None
    ):
        """
        Update a proxy host

        Args:
            proxy_id (int): Proxy id
            domain_names (list[str]): Domain names

        Returns:
            dict: Proxy host
        """
        # Get proxy host by id
        req_json = self.get_proxy_host_by_id(proxy_id)
        try:
            if req_json is None:
                raise CustomException(status_code=400, message="Invalid Request", details=f"Proxy host:{proxy_id} not found")
            # update domain_names
            req_json["domain_names"] = domain_names
            req_json["certificate_id"] = certificate_id or 0
            if ssl_forced is not None:
                req_json["ssl_forced"] = bool(ssl_forced)
            # delete useless keys from req_json(because the req_json is from get_proxy_host_by_id and update_proxy_host need less keys)
            keys_to_delete = [
                "id",
                "created_on",
                "modified_on",
                "owner_user_id",
                "enabled",
                "certificate",
                "owner",
                "access_list",
                "use_default_location",
                "ipv6",
            ]
            for key in keys_to_delete:
                req_json.pop(key, None)

            response = self.nginx.update_proxy_host(proxy_id=proxy_id, json=req_json)
            if response.status_code == 200:
                return response.json()
            else:
                self._handler_nginx_error(response)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Update proxy host:{proxy_id} error:{e}")
            raise CustomException() from e

    def update_proxy_host_settings(
        self,
        proxy_id: int,
        domain_names: list[str],
        forward_host: str,
        forward_port: int,
        forward_scheme: str = "http",
        certificate_id: int | None = None,
        ssl_forced: bool = False,
    ):
        """
        Update a proxy host's routing target, domains, and certificate binding.
        """
        req_json = self.get_proxy_host_by_id(proxy_id)
        try:
            if req_json is None:
                raise CustomException(status_code=400, message="Invalid Request", details=f"Proxy host:{proxy_id} not found")
            req_json["domain_names"] = domain_names
            req_json["forward_host"] = forward_host
            req_json["forward_port"] = forward_port
            req_json["forward_scheme"] = forward_scheme
            req_json["certificate_id"] = certificate_id or 0
            req_json["ssl_forced"] = bool(ssl_forced)
            keys_to_delete = [
                "id",
                "created_on",
                "modified_on",
                "owner_user_id",
                "enabled",
                "certificate",
                "owner",
                "access_list",
                "use_default_location",
                "ipv6",
            ]
            for key in keys_to_delete:
                req_json.pop(key, None)

            response = self.nginx.update_proxy_host(proxy_id=proxy_id, json=req_json)
            if response.status_code == 200:
                return response.json()
            self._handler_nginx_error(response)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Update proxy host settings:{proxy_id} error:{e}")
            raise CustomException() from e

    def update_proxy_port_by_app(self, proxy_id: int, forward_port: int):
        """
        Update a proxy host's forward port

        Args:
            proxy_id (int): Proxy id
            forward_port (int): Forward port

        Returns:
            dict: Proxy host
        """
        # Get proxy host by id
        req_json = self.get_proxy_host_by_id(proxy_id)
        try:
            if req_json is None:
                raise CustomException(status_code=400, message="Invalid Request", details=f"Proxy host:{proxy_id} not found")
            # update forward_port
            req_json["forward_port"] = forward_port
            # delete useless keys from req_json(because the req_json is from get_proxy_host_by_id and update_proxy_host need less keys)
            keys_to_delete = [
                "id",
                "created_on",
                "modified_on",
                "owner_user_id",
                "enabled",
                "certificate",
                "owner",
                "access_list",
                "use_default_location",
                "ipv6",
            ]
            for key in keys_to_delete:
                req_json.pop(key, None)

            response = self.nginx.update_proxy_host(proxy_id=proxy_id, json=req_json)
            if response.status_code == 200:
                return response.json()
            else:
                self._handler_nginx_error(response)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Update proxy host:{proxy_id} error:{e}")
            raise CustomException() from e

    def get_proxy_host_by_app(self, app_id: str):
        """
        Get proxy host by app

        Args:
            app_id (str): App id

        Returns:
            list[dict]: Proxy hosts
        """
        response = self.nginx.get_proxy_hosts()
        try:
            if response.status_code == 200:
                proxys_host = response.json()
                proxy_result = []
                for proxy_host in proxys_host:
                    if proxy_host.get("forward_host") == app_id:
                        proxy_result.append(proxy_host)
                return proxy_result
            else:
                self._handler_nginx_error(response)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Get proxy host by app:{app_id} error:{e}")
            raise CustomException() from e

    def remove_proxy_host_by_app(self, app_id: str):
        """
        Remove proxy host by app

        Args:
            app_id (str): App id
        """
        proxy_hosts = self.get_proxy_host_by_app(app_id)
        try:
            if proxy_hosts:
                for proxy_host in proxy_hosts:
                    response = self.nginx.delete_proxy_host(proxy_host.get("id"))
                    if response.status_code != 200:
                        self._handler_nginx_error(response)
        except CustomException:
            raise
        except Exception as e:
            logger.error(f"Remove proxy host by app:{app_id} error:{e}")
            raise CustomException() from e

    def remove_proxy_host_by_id(self, proxy_id: int):
        """
        Remove proxy host by id

        Args:
            proxy_id (int): Proxy id
        """
        response = self.nginx.delete_proxy_host(proxy_id)
        if response.status_code != 200:
            self._handler_nginx_error(response)

    def get_proxy_hosts(self):
        """
        Get proxy hosts

        Returns:
            list[dict]: Proxy hosts
        """
        response = self.nginx.get_proxy_hosts()
        if response.status_code == 200:
            return response.json()
        else:
            self._handler_nginx_error(response)

    def get_proxy_host_by_id(self, proxy_id: int):
        """
        Get proxy host by id

        Args:
            proxy_id (int): Proxy id

        Returns:
            dict: Proxy host
        """
        proxy_hosts = self.get_proxy_hosts()
        try:
            for proxy_host in proxy_hosts:
                if proxy_host.get("id") == proxy_id:
                    return proxy_host
            return None
        except Exception as e:
            logger.error(f"Get proxy host by id:{proxy_id} error:{e}")
            raise CustomException() from e

    def get_all_certificates(self):
        """
        Get all certificates

        Returns:
            list[dict]: Certificates
        """
        response = self.nginx.get_certificates()
        if response.status_code == 200:
            return response.json()
        else:
            self._handler_nginx_error(response)

    def request_letsencrypt_certificate(
        self, email: str, domain_names: list[str], proxy_id: int | None = None, ssl_forced: bool | None = None
    ):
        """
        Request a Let's Encrypt certificate and optionally bind it to a proxy host.
        """
        response = self.nginx.create_certificate(
            domain_names=domain_names,
            email=email,
            nice_name=domain_names[0] if domain_names else email,
        )
        if response.status_code not in [200, 201]:
            self._handler_nginx_error(response)

        certificate = response.json()
        if proxy_id is not None:
            self.update_proxy_by_app(proxy_id, domain_names, certificate.get("id"), ssl_forced=ssl_forced)
        return certificate

    def upload_custom_certificate(
        self,
        nice_name: str,
        certificate_pem: str,
        key_pem: str,
        proxy_id: int | None = None,
        domain_names: list[str] | None = None,
        ssl_forced: bool | None = None,
    ):
        """
        Upload a custom SSL certificate and optionally bind it to a proxy host.
        """
        response = self.nginx.create_custom_certificate(nice_name=nice_name, certificate_pem=certificate_pem, key_pem=key_pem)
        if response.status_code not in [200, 201]:
            self._handler_nginx_error(response)

        certificate = response.json()
        if proxy_id is not None and domain_names:
            self.update_proxy_by_app(proxy_id, domain_names, certificate.get("id"), ssl_forced=ssl_forced)
        return certificate

    def ensure_inner_certificate(self) -> dict | None:
        """
        Ensure the built-in 'websoft9-inner' self-signed certificate exists in Nginx Proxy Manager.
        """
        certificates = self.get_all_certificates() or []
        for cert in certificates:
            if isinstance(cert, dict) and cert.get("nice_name") == "websoft9-inner" and cert.get("id"):
                return cert

        data_root = Path(os.getenv("WEBSOFT9_DATA_ROOT", "/opt/websoft9/data"))
        ssl_dir = Path(os.getenv("WEBSOFT9_NPM_SSL_DIR", str(data_root / "custom_ssl")))
        cert_file = Path(os.getenv("WEBSOFT9_NPM_CERT_MARKER", str(ssl_dir / "websoft9-self-signed.cert")))
        key_file = Path(os.getenv("WEBSOFT9_NPM_SSL_KEY_PATH", str(ssl_dir / "websoft9-self-signed.key")))

        if not (cert_file.is_file() and key_file.is_file() and cert_file.stat().st_size > 0 and key_file.stat().st_size > 0):
            try:
                cert_file.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        "openssl",
                        "req",
                        "-x509",
                        "-newkey",
                        "rsa:4096",
                        "-nodes",
                        "-keyout",
                        str(key_file),
                        "-out",
                        str(cert_file),
                        "-days",
                        "3650",
                        "-subj",
                        "/CN=Websoft9 Universal Certificate",
                        "-addext",
                        "basicConstraints=critical,CA:TRUE",
                        "-addext",
                        "keyUsage=digitalSignature,keyEncipherment",
                        "-addext",
                        "extendedKeyUsage=serverAuth",
                        "-addext",
                        "subjectAltName=DNS:*,IP:0.0.0.0",
                    ],
                    check=True,
                    capture_output=True,
                    timeout=30,
                )
                cert_file.chmod(0o644)
                key_file.chmod(0o600)
            except Exception as exc:
                logger.warning(f"Failed to generate fallback self-signed certificate files: {exc}")
                return None

        try:
            cert_pem = cert_file.read_text(encoding="utf-8").strip()
            key_pem = key_file.read_text(encoding="utf-8").strip()
            if not cert_pem or not key_pem:
                return None
            uploaded: dict[str, Any] = self.upload_custom_certificate(
                nice_name="websoft9-inner", certificate_pem=cert_pem, key_pem=key_pem
            )
            return uploaded
        except Exception as exc:
            logger.warning(f"Failed to register websoft9-inner certificate in Nginx Proxy Manager: {exc}")
            return None

    @staticmethod
    def _resolve_default_letsencrypt_email(domain_names: list[str]) -> str:
        try:
            from src.services.smtp_service import SmtpService

            smtp_cfg = SmtpService().get_settings()
            from_email = str(smtp_cfg.from_email or "").strip()
            if "@" in from_email and "." in from_email.split("@")[-1]:
                return from_email
        except Exception:
            pass

        try:
            npm_creds = IntegrationCredentialProvider().get_npm_credentials()
            if "@" in npm_creds.username and not npm_creds.username.endswith("@mydomain.com"):
                return npm_creds.username
        except Exception:
            pass

        for domain in domain_names or []:
            cleaned = str(domain or "").strip().lower()
            if "." in cleaned and not cleaned.startswith("*."):
                try:
                    ipaddress.ip_address(cleaned)
                except ValueError:
                    return f"admin@{cleaned}"
        return "admin@websoft9.com"

    def provision_https_for_proxy_host(
        self,
        proxy_id: int,
        domain_names: list[str],
        email: str | None = None,
    ) -> dict:
        """
        Provision HTTPS for a proxy host:
        1. Attempt Let's Encrypt certificate issuance first when domains are valid hostnames.
        2. Fall back to the built-in 'websoft9-inner' certificate with ssl_forced=True if Let's Encrypt fails.
        """
        cleaned_domains = [str(d).strip() for d in (domain_names or []) if str(d).strip()]
        can_try_letsencrypt = bool(cleaned_domains)
        for domain in cleaned_domains:
            try:
                ipaddress.ip_address(domain)
                can_try_letsencrypt = False
                break
            except ValueError:
                if "." not in domain:
                    can_try_letsencrypt = False
                    break

        if can_try_letsencrypt:
            resolved_email = (email or "").strip() or self._resolve_default_letsencrypt_email(cleaned_domains)
            try:
                cert = self.request_letsencrypt_certificate(resolved_email, cleaned_domains)
                cert_id = cert.get("id") if isinstance(cert, dict) else None
                if cert_id:
                    updated: dict[str, Any] = self.update_proxy_by_app(
                        proxy_id, cleaned_domains, certificate_id=cert_id, ssl_forced=True
                    )
                    return updated
            except Exception as exc:
                logger.warning(
                    f"Automatic Let's Encrypt certificate request failed for {cleaned_domains}; "
                    f"falling back to websoft9-inner certificate: {exc}"
                )

        inner_cert = self.ensure_inner_certificate()
        inner_cert_id = inner_cert.get("id") if isinstance(inner_cert, dict) else None
        if not inner_cert_id:
            raise CustomException(
                status_code=500,
                message="Certificate Provisioning Failed",
                details="Failed to issue Let's Encrypt certificate and fallback websoft9-inner certificate is unavailable",
            )
        fallback_updated: dict[str, Any] = self.update_proxy_by_app(
            proxy_id, cleaned_domains, certificate_id=inner_cert_id, ssl_forced=True
        )
        return fallback_updated

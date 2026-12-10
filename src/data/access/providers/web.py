"""Bounded HTTP client for explicitly approved provider hosts."""

from __future__ import annotations

from dataclasses import dataclass
import http.client
import socket
from types import MappingProxyType
from typing import Callable, Mapping, Protocol
from urllib.parse import urlsplit

from .base import (
    ProviderConfigurationError,
    ProviderResponseError,
    ProviderTimeoutError,
)


class _Connection(Protocol):
    sock: object

    def connect(self) -> None: ...

    def request(
        self,
        method: str,
        target: str,
        body: bytes | None,
        headers: dict[str, str],
    ) -> None: ...

    def getresponse(self) -> object: ...

    def close(self) -> None: ...


ConnectionFactory = Callable[[str, str, int | None, float], _Connection]


@dataclass(frozen=True)
class ApprovedWebResponse:
    status: int
    body: bytes
    headers: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "body", bytes(self.body))
        object.__setattr__(self, "headers", MappingProxyType(dict(self.headers)))


def _default_connection_factory(
    scheme: str,
    host: str,
    port: int | None,
    timeout: float,
) -> _Connection:
    connection_type = (
        http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    )
    return connection_type(host=host, port=port, timeout=timeout)


class ApprovedWebClient:
    """Perform bounded GETs only against an explicit scheme/host allowlist."""

    name = "approved_web"

    def __init__(
        self,
        *,
        allowed_hosts: tuple[str, ...],
        allowed_schemes: tuple[str, ...] = ("https",),
        connect_timeout: float = 5.0,
        read_timeout: float = 15.0,
        connection_factory: ConnectionFactory | None = None,
    ) -> None:
        hosts = tuple(host.strip().lower() for host in allowed_hosts if host.strip())
        schemes = tuple(scheme.strip().lower() for scheme in allowed_schemes if scheme.strip())
        if not hosts:
            raise ProviderConfigurationError("approved_web requires an allowed host")
        if not schemes or any(scheme not in {"http", "https"} for scheme in schemes):
            raise ProviderConfigurationError("approved_web has an invalid scheme allowlist")
        if connect_timeout <= 0 or read_timeout <= 0:
            raise ProviderConfigurationError("approved_web timeouts must be positive")
        self.allowed_hosts = tuple(dict.fromkeys(hosts))
        self.allowed_schemes = tuple(dict.fromkeys(schemes))
        self.connect_timeout = float(connect_timeout)
        self.read_timeout = float(read_timeout)
        self._connection_factory = connection_factory or _default_connection_factory

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> ApprovedWebResponse:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        host = parsed.hostname.lower() if parsed.hostname else ""
        if scheme not in self.allowed_schemes:
            raise ProviderConfigurationError(
                f"approved_web scheme is not allowed: {scheme or '<missing>'}"
            )
        if host not in self.allowed_hosts:
            raise ProviderConfigurationError(
                f"approved_web host is not allowed: {host or '<missing>'}"
            )
        if parsed.username is not None or parsed.password is not None:
            raise ProviderConfigurationError("approved_web URLs must not contain credentials")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ProviderConfigurationError("approved_web URL has an invalid port") from exc

        connection: _Connection | None = None
        try:
            connection = self._connection_factory(
                scheme,
                host,
                port,
                self.connect_timeout,
            )
            connection.connect()
            sock = getattr(connection, "sock", None)
            if sock is None or not hasattr(sock, "settimeout"):
                raise ProviderResponseError("approved_web connection has no active socket")
            sock.settimeout(self.read_timeout)
            target = parsed.path or "/"
            if parsed.query:
                target = f"{target}?{parsed.query}"
            connection.request("GET", target, None, dict(headers or {}))
            response = connection.getresponse()
            status = int(getattr(response, "status"))
            body = response.read()
            response_headers = dict(getattr(response, "headers", {}))
            if status >= 400:
                raise ProviderResponseError(f"approved_web returned HTTP {status}")
            return ApprovedWebResponse(status=status, body=body, headers=response_headers)
        except (TimeoutError, socket.timeout) as exc:
            raise ProviderTimeoutError("approved_web request timed out") from exc
        except (ProviderConfigurationError, ProviderResponseError):
            raise
        except (OSError, http.client.HTTPException, TypeError, ValueError) as exc:
            raise ProviderResponseError(f"approved_web request failed: {exc}") from exc
        finally:
            if connection is not None:
                connection.close()

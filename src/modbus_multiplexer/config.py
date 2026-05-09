from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypeAlias, cast

import yaml

ServerProtocol = Literal["tcp", "rtu-over-tcp"]


@dataclass(slots=True, frozen=True)
class SerialConfig:
    port: str
    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 1
    timeout: float = 1.0


@dataclass(slots=True, frozen=True)
class TcpListenerConfig:
    name: str
    host: str = "0.0.0.0"
    port: int = 5020
    protocol: ServerProtocol = "tcp"


@dataclass(slots=True, frozen=True)
class SerialListenerConfig:
    name: str
    port: str
    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 1
    timeout: float = 1.0


ListenerConfig: TypeAlias = TcpListenerConfig | SerialListenerConfig


@dataclass(slots=True, frozen=True)
class ProxyConfig:
    downstream: SerialConfig
    listeners: tuple[ListenerConfig, ...]
    queue_size: int = 100
    remote_device_id: int | None = None
    log_level: str = "INFO"
    log_frame_checks: bool = False
    response_delay: float | None = None
    connect_retries: int = 3


class ConfigError(ValueError):
    """Raised when the proxy configuration file is invalid."""


def load_config(path: str | Path) -> ProxyConfig:
    with Path(path).open() as file:
        loaded = yaml.safe_load(file)
    return parse_config(loaded)


def parse_config(loaded: object) -> ProxyConfig:
    if not isinstance(loaded, dict):
        raise ConfigError("Configuration must be a YAML mapping")

    config = cast(dict[str, Any], loaded)
    version = config.get("version", 1)
    if version != 1:
        raise ConfigError(f"Unsupported config version: {version}")

    downstream = _serial_config(_required_mapping(config, "downstream"))
    listeners = tuple(
        _listener_config(listener) for listener in _required_list(config, "listeners")
    )
    if not listeners:
        raise ConfigError("At least one listener is required")

    queue = _optional_mapping(config, "queue")
    logging = _optional_mapping(config, "logging")
    timing = _optional_mapping(config, "timing")
    downstream_options = _optional_mapping(config, "downstream_options")

    queue_size = _positive_int(queue.get("size", 100), "queue.size")
    response_delay = _optional_non_negative_float(
        timing.get("response_delay"),
        "timing.response_delay",
    )
    connect_retries = _non_negative_int(
        downstream_options.get("connect_retries", 3),
        "downstream_options.connect_retries",
    )
    remote_device_id = _optional_int(
        downstream_options.get("remote_device_id"),
        "downstream_options.remote_device_id",
    )
    log_level = _str(logging.get("level", "INFO"), "logging.level")
    log_frame_checks = _bool(
        logging.get("frame_checks", False),
        "logging.frame_checks",
    )

    _validate_listeners(listeners, downstream)

    return ProxyConfig(
        downstream=downstream,
        listeners=listeners,
        queue_size=queue_size,
        remote_device_id=remote_device_id,
        log_level=log_level,
        log_frame_checks=log_frame_checks,
        response_delay=response_delay,
        connect_retries=connect_retries,
    )


def _listener_config(raw: object) -> ListenerConfig:
    if not isinstance(raw, dict):
        raise ConfigError("Each listener must be a YAML mapping")
    listener = cast(dict[str, Any], raw)
    listener_type = _str(listener.get("type"), "listeners[].type")
    if listener_type == "tcp":
        protocol = _str(listener.get("protocol", "tcp"), "listeners[].protocol")
        if protocol not in ("tcp", "rtu-over-tcp"):
            raise ConfigError("listeners[].protocol must be 'tcp' or 'rtu-over-tcp'")
        return TcpListenerConfig(
            name=_str(listener.get("name"), "listeners[].name"),
            host=_str(listener.get("host", "0.0.0.0"), "listeners[].host"),
            port=_positive_int(listener.get("port", 5020), "listeners[].port"),
            protocol=cast(ServerProtocol, protocol),
        )
    if listener_type == "serial":
        return SerialListenerConfig(
            name=_str(listener.get("name"), "listeners[].name"),
            port=_str(listener.get("port"), "listeners[].port"),
            baudrate=_positive_int(
                listener.get("baudrate", 9600), "listeners[].baudrate"
            ),
            bytesize=_positive_int(listener.get("bytesize", 8), "listeners[].bytesize"),
            parity=_parity(listener.get("parity", "N"), "listeners[].parity"),
            stopbits=_positive_int(listener.get("stopbits", 1), "listeners[].stopbits"),
            timeout=_positive_float(
                listener.get("timeout", 1.0), "listeners[].timeout"
            ),
        )
    raise ConfigError("listeners[].type must be 'tcp' or 'serial'")


def _serial_config(raw: dict[str, Any]) -> SerialConfig:
    return SerialConfig(
        port=_str(raw.get("port"), "downstream.port"),
        baudrate=_positive_int(raw.get("baudrate", 9600), "downstream.baudrate"),
        bytesize=_positive_int(raw.get("bytesize", 8), "downstream.bytesize"),
        parity=_parity(raw.get("parity", "N"), "downstream.parity"),
        stopbits=_positive_int(raw.get("stopbits", 1), "downstream.stopbits"),
        timeout=_positive_float(raw.get("timeout", 1.0), "downstream.timeout"),
    )


def _validate_listeners(
    listeners: tuple[ListenerConfig, ...],
    downstream: SerialConfig,
) -> None:
    names: set[str] = set()
    tcp_addresses: set[tuple[str, int]] = set()
    for listener in listeners:
        if listener.name in names:
            raise ConfigError(f"Duplicate listener name: {listener.name}")
        names.add(listener.name)

        if isinstance(listener, TcpListenerConfig):
            address = (listener.host, listener.port)
            if address in tcp_addresses:
                raise ConfigError(
                    f"Duplicate TCP listener address: {listener.host}:{listener.port}"
                )
            tcp_addresses.add(address)
        elif listener.port == downstream.port:
            raise ConfigError(
                f"Serial listener {listener.name!r} reuses downstream port {listener.port!r}"
            )


def _required_mapping(config: dict[str, Any], key: str) -> dict[str, Any]:
    value = config.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a YAML mapping")
    return cast(dict[str, Any], value)


def _optional_mapping(config: dict[str, Any], key: str) -> dict[str, Any]:
    value = config.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a YAML mapping")
    return cast(dict[str, Any], value)


def _required_list(config: dict[str, Any], key: str) -> list[object]:
    value = config.get(key)
    if not isinstance(value, list):
        raise ConfigError(f"{key} must be a YAML list")
    return value


def _str(value: object, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise ConfigError(f"{field} must be a non-empty string")
    return value


def _bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{field} must be a boolean")
    return value


def _optional_int(value: object, field: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int):
        raise ConfigError(f"{field} must be an integer")
    return value


def _positive_int(value: object, field: str) -> int:
    if not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{field} must be a positive integer")
    return value


def _non_negative_int(value: object, field: str) -> int:
    if not isinstance(value, int) or value < 0:
        raise ConfigError(f"{field} must be a non-negative integer")
    return value


def _positive_float(value: object, field: str) -> float:
    if not isinstance(value, (float, int)) or value <= 0:
        raise ConfigError(f"{field} must be a positive number")
    return float(value)


def _optional_non_negative_float(value: object, field: str) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (float, int)) or value < 0:
        raise ConfigError(f"{field} must be a non-negative number")
    return float(value)


def _parity(value: object, field: str) -> str:
    parity = _str(value, field).upper()
    if parity not in ("N", "E", "O"):
        raise ConfigError(f"{field} must be 'N', 'E', or 'O'")
    return parity

from dataclasses import dataclass
from typing import Literal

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
class TcpConfig:
    host: str = "0.0.0.0"
    port: int = 5020
    protocol: ServerProtocol = "tcp"


@dataclass(slots=True, frozen=True)
class ListenerSerialConfig:
    port: str
    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 1
    timeout: float = 1.0


@dataclass(slots=True, frozen=True)
class ProxyConfig:
    serial: SerialConfig
    tcp: TcpConfig = TcpConfig()
    listener_serial: ListenerSerialConfig | None = None
    queue_size: int = 100
    remote_device_id: int | None = None
    log_level: str = "INFO"
    connect_retries: int = 3

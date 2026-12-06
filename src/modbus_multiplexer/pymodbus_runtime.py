import asyncio
import logging
from contextlib import suppress
from typing import Protocol, cast

from pymodbus.datastore import ModbusServerContext

from .config import ProxyConfig, SerialListenerConfig, TcpListenerConfig
from .proxy import AsyncRtuClient, ProxyDeviceContext

LOG = logging.getLogger(__name__)
PYMODBUS_MISSED_FRAME_CHECK_MESSAGE = "Frame check failed"


class AsyncServer(Protocol):
    async def serve_forever(self, *, background: bool = False) -> None: ...
    async def shutdown(self) -> None: ...


class PymodbusSerialClientAdapter(AsyncRtuClient):
    """Thin runtime adapter around AsyncModbusSerialClient."""

    def __init__(self, config: ProxyConfig) -> None:
        from pymodbus.client import AsyncModbusSerialClient
        from pymodbus.framer import FramerType

        self._client = AsyncModbusSerialClient(
            port=config.downstream.port,
            framer=FramerType.RTU,
            baudrate=config.downstream.baudrate,
            bytesize=config.downstream.bytesize,
            parity=config.downstream.parity,
            stopbits=config.downstream.stopbits,
            timeout=config.downstream.timeout,
            retries=config.connect_retries,
        )

    async def connect(self) -> bool:
        return await self._client.connect()

    async def close(self) -> None:
        self._client.close()

    async def read_coils(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ):
        return await self._client.read_coils(
            address=address,
            count=count,
            device_id=device_id,
        )

    async def read_discrete_inputs(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ):
        return await self._client.read_discrete_inputs(
            address=address,
            count=count,
            device_id=device_id,
        )

    async def read_holding_registers(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ):
        return await self._client.read_holding_registers(
            address=address,
            count=count,
            device_id=device_id,
        )

    async def read_input_registers(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ):
        return await self._client.read_input_registers(
            address=address,
            count=count,
            device_id=device_id,
        )


class SuppressPymodbusMissedFrameChecks(logging.Filter):
    """Drop noisy PyModbus RTU frame-hunting debug messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno != logging.DEBUG:
            return True
        if not record.name.startswith("pymodbus"):
            return True
        return PYMODBUS_MISSED_FRAME_CHECK_MESSAGE not in record.getMessage()


def _configure_logging(log_level: str, *, frame_checks: bool) -> None:
    logging.basicConfig(
        level=getattr(logging, log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    pymodbus_logger = logging.getLogger("pymodbus.logging")
    pymodbus_logger.filters = [
        log_filter
        for log_filter in pymodbus_logger.filters
        if not isinstance(log_filter, SuppressPymodbusMissedFrameChecks)
    ]
    for handler in logging.getLogger().handlers:
        handler.filters = [
            log_filter
            for log_filter in handler.filters
            if not isinstance(log_filter, SuppressPymodbusMissedFrameChecks)
        ]

    if frame_checks:
        return

    frame_filter = SuppressPymodbusMissedFrameChecks()
    pymodbus_logger.addFilter(frame_filter)
    for handler in logging.getLogger().handlers:
        handler.addFilter(frame_filter)


class ProxyServerContext(ModbusServerContext):
    """Server context that preserves the incoming client unit id."""

    def __init__(self, device_context: ProxyDeviceContext) -> None:
        super().__init__()
        self._device_context = device_context

    async def async_getValues(
        self,
        device_id: int,
        func_code: int,
        address: int,
        count: int = 1,
    ):
        return await self._device_context.async_getValues(
            func_code,
            address,
            count,
            device_id=device_id,
        )

    async def async_setValues(
        self,
        device_id: int,
        func_code: int,
        address: int,
        values: list[int] | list[bool],
    ):
        return await self._device_context.async_setValues(
            func_code,
            address,
            values,
            device_id=device_id,
        )

    def device_ids(self) -> list[int]:
        return [0]


async def serve_proxy(config: ProxyConfig) -> None:
    from pymodbus.framer import FramerType
    from pymodbus.server import ModbusSerialServer, ModbusTcpServer

    _configure_logging(config.log_level, frame_checks=config.log_frame_checks)

    from .proxy import ModbusProxyDispatcher

    dispatcher = ModbusProxyDispatcher(
        PymodbusSerialClientAdapter(config),
        queue_size=config.queue_size,
        remote_device_id=config.remote_device_id,
        target=(
            f"downstream(serial:{config.downstream.port},"
            f"baudrate={config.downstream.baudrate})"
        ),
    )
    servers: list[AsyncServer] = []

    for listener in config.listeners:
        if isinstance(listener, TcpListenerConfig):
            source = (
                f"{listener.name}(tcp:{listener.host}:{listener.port},"
                f"protocol={listener.protocol})"
            )
            context = ProxyServerContext(
                ProxyDeviceContext(
                    dispatcher,
                    source=source,
                    response_delay=config.response_delay,
                )
            )
            tcp_server = ModbusTcpServer(
                context=context,
                address=(listener.host, listener.port),
                framer=(
                    FramerType.SOCKET if listener.protocol == "tcp" else FramerType.RTU
                ),
            )
            servers.append(cast(AsyncServer, tcp_server))
        elif isinstance(listener, SerialListenerConfig):
            source = (
                f"{listener.name}(serial:{listener.port},baudrate={listener.baudrate})"
            )
            context = ProxyServerContext(
                ProxyDeviceContext(
                    dispatcher,
                    source=source,
                    response_delay=config.response_delay,
                )
            )
            upstream_serial_server = ModbusSerialServer(
                context=context,
                framer=FramerType.RTU,
                port=listener.port,
                baudrate=listener.baudrate,
                bytesize=listener.bytesize,
                parity=listener.parity,
                stopbits=listener.stopbits,
                timeout=listener.timeout,
            )
            servers.append(cast(AsyncServer, upstream_serial_server))

    await dispatcher.start()
    LOG.info(
        "Starting Modbus proxy downstream_port=%s listeners=%s remote_device_id=%s",
        config.downstream.port,
        [listener.name for listener in config.listeners],
        config.remote_device_id,
    )

    server_tasks = [
        asyncio.create_task(server.serve_forever(), name=type(server).__name__)
        for server in servers
    ]

    try:
        await asyncio.gather(*server_tasks)
    except asyncio.CancelledError:
        LOG.info("Proxy server cancelled")
        raise
    finally:
        for server in reversed(servers):
            with suppress(Exception):
                await server.shutdown()
        for task in server_tasks:
            with suppress(Exception):
                await task
        await dispatcher.stop()

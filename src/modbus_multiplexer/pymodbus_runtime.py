import asyncio
import logging
from contextlib import suppress
from typing import Protocol, cast

from pymodbus.datastore import ModbusServerContext

from .config import ProxyConfig
from .proxy import AsyncRtuClient, ProxyDeviceContext

LOG = logging.getLogger(__name__)


class AsyncServer(Protocol):
    async def serve_forever(self, *, background: bool = False) -> None: ...
    async def shutdown(self) -> None: ...


class PymodbusSerialClientAdapter(AsyncRtuClient):
    """Thin runtime adapter around AsyncModbusSerialClient."""

    def __init__(self, config: ProxyConfig) -> None:
        from pymodbus.client import AsyncModbusSerialClient
        from pymodbus.framer import FramerType

        self._client = AsyncModbusSerialClient(
            port=config.serial.port,
            framer=FramerType.RTU,
            baudrate=config.serial.baudrate,
            bytesize=config.serial.bytesize,
            parity=config.serial.parity,
            stopbits=config.serial.stopbits,
            timeout=config.serial.timeout,
            retries=config.connect_retries,
        )

    async def connect(self) -> bool:
        return await self._client.connect()

    async def close(self) -> None:
        self._client.close()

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

    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    from .proxy import ModbusProxyDispatcher

    dispatcher = ModbusProxyDispatcher(
        PymodbusSerialClientAdapter(config),
        queue_size=config.queue_size,
        remote_device_id=config.remote_device_id,
    )
    device_context = ProxyDeviceContext(dispatcher)
    context = ProxyServerContext(device_context)
    servers: list[AsyncServer] = []
    tcp_server = ModbusTcpServer(
        context=context,
        address=(config.tcp.host, config.tcp.port),
        framer=(FramerType.SOCKET if config.tcp.protocol == "tcp" else FramerType.RTU),
    )
    servers.append(cast(AsyncServer, tcp_server))

    if config.listener_serial is not None:
        serial_listener = config.listener_serial
        upstream_serial_server = ModbusSerialServer(
            context=context,
            framer=FramerType.RTU,
            port=serial_listener.port,
            baudrate=serial_listener.baudrate,
            bytesize=serial_listener.bytesize,
            parity=serial_listener.parity,
            stopbits=serial_listener.stopbits,
            timeout=serial_listener.timeout,
        )
        servers.append(cast(AsyncServer, upstream_serial_server))

    await dispatcher.start()
    LOG.info(
        (
            "Starting Modbus proxy host=%s port=%s tcp_protocol=%s "
            "serial_port=%s upstream_serial_port=%s remote_device_id=%s"
        ),
        config.tcp.host,
        config.tcp.port,
        config.tcp.protocol,
        config.serial.port,
        config.listener_serial.port if config.listener_serial is not None else None,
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

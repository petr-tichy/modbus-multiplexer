import asyncio
import logging
from contextlib import suppress
from typing import cast

from .config import ProxyConfig
from .proxy import AsyncRtuClient, ProxyDeviceContext

LOG = logging.getLogger(__name__)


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


class ProxyServerContext:
    """Server context that preserves the incoming TCP unit id."""

    def __init__(self, device_context: ProxyDeviceContext) -> None:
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
    from pymodbus.datastore import ModbusServerContext
    from pymodbus.framer import FramerType
    from pymodbus.server import ModbusTcpServer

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
    context = cast(ModbusServerContext, ProxyServerContext(device_context))
    server = ModbusTcpServer(
        context=context,
        address=(config.tcp.host, config.tcp.port),
        framer=(FramerType.SOCKET if config.tcp.protocol == "tcp" else FramerType.RTU),
    )

    await dispatcher.start()
    LOG.info(
        (
            "Starting Modbus proxy host=%s port=%s tcp_protocol=%s "
            "serial_port=%s remote_device_id=%s"
        ),
        config.tcp.host,
        config.tcp.port,
        config.tcp.protocol,
        config.serial.port,
        config.remote_device_id,
    )

    try:
        await server.serve_forever()
    except asyncio.CancelledError:
        LOG.info("Proxy server cancelled")
        raise
    finally:
        with suppress(Exception):
            await server.shutdown()
        await dispatcher.stop()

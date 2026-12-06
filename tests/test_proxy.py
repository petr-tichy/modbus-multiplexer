import asyncio
import unittest
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from pymodbus.exceptions import ConnectionException, ModbusIOException

from modbus_multiplexer.proxy import (
    READ_COILS,
    READ_DISCRETE_INPUTS,
    READ_HOLDING_REGISTERS,
    READ_INPUT_REGISTERS,
    ExcCodes,
    ModbusProxyDispatcher,
    ProxyDeviceContext,
    ProxyQueueFullError,
)


@dataclass
class FakeResponse:
    registers: list[int]
    exception_code: int | None = None
    bits: list[bool] = field(default_factory=list)

    def isError(self) -> bool:
        return self.exception_code is not None


class FakeRtuClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, int, int]] = []
        self.active_calls = 0
        self.max_active_calls = 0
        self.connected = False
        self.closed = False
        self._delay = asyncio.Event()
        self._delay.set()
        self.read_holding_override: (
            Callable[[int, int, int], Awaitable[FakeResponse]] | None
        ) = None
        self.response_factory = lambda _, address, count, device_id: FakeResponse(
            registers=[address + count + device_id]
        )

    async def connect(self) -> bool:
        self.connected = True
        return True

    async def close(self) -> None:
        self.closed = True

    async def read_coils(
        self, address: int, count: int, *, device_id: int
    ) -> FakeResponse:
        return await self._read("coils", address, count, device_id)

    async def read_discrete_inputs(
        self, address: int, count: int, *, device_id: int
    ) -> FakeResponse:
        return await self._read("discrete", address, count, device_id)

    async def read_holding_registers(
        self, address: int, count: int, *, device_id: int
    ) -> FakeResponse:
        if self.read_holding_override is not None:
            return await self.read_holding_override(address, count, device_id)
        return await self._read("holding", address, count, device_id)

    async def read_input_registers(
        self, address: int, count: int, *, device_id: int
    ) -> FakeResponse:
        return await self._read("input", address, count, device_id)

    async def _read(
        self, method: str, address: int, count: int, device_id: int
    ) -> FakeResponse:
        self.calls.append((method, address, count, device_id))
        self.active_calls += 1
        self.max_active_calls = max(self.max_active_calls, self.active_calls)
        try:
            await self._delay.wait()
            return self.response_factory(method, address, count, device_id)
        finally:
            self.active_calls -= 1


class ModbusProxyDispatcherTests(unittest.IsolatedAsyncioTestCase):
    async def test_dispatcher_serializes_concurrent_requests(self) -> None:
        client = FakeRtuClient()
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        await dispatcher.start()

        first = asyncio.create_task(
            dispatcher.submit(
                func_code=READ_HOLDING_REGISTERS,
                address=10,
                count=2,
                device_id=7,
            )
        )
        second = asyncio.create_task(
            dispatcher.submit(
                func_code=READ_INPUT_REGISTERS,
                address=20,
                count=3,
                device_id=7,
            )
        )

        results = await asyncio.gather(first, second)
        await dispatcher.stop()

        self.assertEqual(results, [[19], [30]])
        self.assertEqual(client.max_active_calls, 1)
        self.assertEqual(
            client.calls,
            [("holding", 10, 2, 7), ("input", 20, 3, 7)],
        )

    async def test_dispatcher_can_remap_device_id(self) -> None:
        client = FakeRtuClient()
        address = 1
        count = 1
        request_device_id = 9
        remote_device_id = 42
        expected_registers = [address + count + remote_device_id]

        dispatcher = ModbusProxyDispatcher(
            client,
            queue_size=10,
            remote_device_id=remote_device_id,
        )
        await dispatcher.start()

        result = await dispatcher.submit(
            func_code=READ_HOLDING_REGISTERS,
            address=address,
            count=count,
            device_id=request_device_id,
        )

        await dispatcher.stop()
        self.assertEqual(result, expected_registers)
        self.assertEqual(
            client.calls,
            [("holding", address, count, remote_device_id)],
        )

    async def test_dispatcher_logs_source_and_target(self) -> None:
        client = FakeRtuClient()
        dispatcher = ModbusProxyDispatcher(
            client,
            queue_size=10,
            target="downstream(serial:/dev/ttyUSB0,baudrate=57600)",
        )
        await dispatcher.start()

        with self.assertLogs("modbus_multiplexer.proxy", level="INFO") as logs:
            result = await dispatcher.submit(
                source="upstream(serial:/dev/ttyUSB1,baudrate=38400)",
                func_code=READ_HOLDING_REGISTERS,
                address=1,
                count=1,
                device_id=1,
            )

        await dispatcher.stop()
        self.assertEqual(result, [3])
        self.assertIn(
            "source=upstream(serial:/dev/ttyUSB1,baudrate=38400)",
            logs.output[0],
        )
        self.assertIn(
            "target=downstream(serial:/dev/ttyUSB0,baudrate=57600)",
            logs.output[0],
        )

    async def test_context_returns_exception_code_from_rtu_error(self) -> None:
        client = FakeRtuClient()
        client.response_factory = lambda _, address, count, device_id: FakeResponse(
            registers=[], exception_code=ExcCodes.ILLEGAL_ADDRESS
        )
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(READ_HOLDING_REGISTERS, 12, 2)

        await dispatcher.stop()
        self.assertEqual(result, ExcCodes.ILLEGAL_ADDRESS)

    async def test_context_applies_response_delay_after_rtu_read(self) -> None:
        client = FakeRtuClient()
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher, response_delay=0.001)
        await dispatcher.start()

        started_at = asyncio.get_running_loop().time()
        result = await context.async_getValues(READ_HOLDING_REGISTERS, 12, 2)

        await dispatcher.stop()
        self.assertEqual(result, [15])
        self.assertGreaterEqual(asyncio.get_running_loop().time() - started_at, 0.001)

    async def test_context_maps_modbus_io_exception_to_gateway_no_response(
        self,
    ) -> None:
        client = FakeRtuClient()

        async def failing_read(
            address: int, count: int, device_id: int
        ) -> FakeResponse:
            raise ModbusIOException("No response received after 3 retries")

        client.read_holding_override = failing_read
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        with self.assertLogs("modbus_multiplexer.proxy", level="WARNING") as logs:
            result = await context.async_getValues(READ_HOLDING_REGISTERS, 12, 2)

        await dispatcher.stop()
        self.assertEqual(result, ExcCodes.GATEWAY_NO_RESPONSE)
        self.assertIn("No usable RTU response", logs.output[0])
        self.assertIn("source=unknown", logs.output[0])
        self.assertIn("target=downstream", logs.output[0])
        self.assertIn("func=3", logs.output[0])
        self.assertIn("address=12", logs.output[0])
        self.assertIn("count=2", logs.output[0])

    async def test_context_maps_pymodbus_connection_exception_to_gateway_path(
        self,
    ) -> None:
        client = FakeRtuClient()

        async def failing_read(
            address: int, count: int, device_id: int
        ) -> FakeResponse:
            raise ConnectionException("not connected")

        client.read_holding_override = failing_read
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(READ_HOLDING_REGISTERS, 12, 2)

        await dispatcher.stop()
        self.assertEqual(result, ExcCodes.GATEWAY_PATH_UNAVIABLE)

    async def test_context_rejects_unsupported_functions(self) -> None:
        client = FakeRtuClient()
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(0x06, 5, 1)

        await dispatcher.stop()
        self.assertEqual(result, ExcCodes.ILLEGAL_FUNCTION)
        self.assertEqual(client.calls, [])

    async def test_dispatcher_forwards_discrete_inputs_trimmed_to_count(
        self,
    ) -> None:
        client = FakeRtuClient()
        # RTU bit responses are padded to a full byte.
        client.response_factory = lambda _, address, count, device_id: FakeResponse(
            registers=[],
            bits=[True, False, True, False, False, False, False, False],
        )
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(READ_DISCRETE_INPUTS, 100, 3)

        await dispatcher.stop()
        self.assertEqual(result, [True, False, True])
        self.assertEqual(client.calls, [("discrete", 100, 3, 1)])

    async def test_dispatcher_forwards_coils_trimmed_to_count(self) -> None:
        client = FakeRtuClient()
        # RTU bit responses are padded to a full byte.
        client.response_factory = lambda _, address, count, device_id: FakeResponse(
            registers=[],
            bits=[False, True, True, False, True, False, False, False],
        )
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(READ_COILS, 7, 5, device_id=4)

        await dispatcher.stop()
        self.assertEqual(result, [False, True, True, False, True])
        self.assertEqual(client.calls, [("coils", 7, 5, 4)])

    async def test_context_forwards_coil_exception_code(self) -> None:
        client = FakeRtuClient()
        client.response_factory = lambda _, address, count, device_id: FakeResponse(
            registers=[], exception_code=ExcCodes.ILLEGAL_ADDRESS
        )
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(READ_COILS, 7, 5)

        await dispatcher.stop()
        self.assertEqual(result, ExcCodes.ILLEGAL_ADDRESS)
        self.assertEqual(client.calls, [("coils", 7, 5, 1)])

    async def test_context_forwards_discrete_input_exception_code(self) -> None:
        client = FakeRtuClient()
        client.response_factory = lambda _, address, count, device_id: FakeResponse(
            registers=[], exception_code=ExcCodes.ILLEGAL_ADDRESS
        )
        dispatcher = ModbusProxyDispatcher(client, queue_size=10)
        context = ProxyDeviceContext(dispatcher)
        await dispatcher.start()

        result = await context.async_getValues(READ_DISCRETE_INPUTS, 100, 3)

        await dispatcher.stop()
        self.assertEqual(result, ExcCodes.ILLEGAL_ADDRESS)

    async def test_queue_full_is_reported(self) -> None:
        client = FakeRtuClient()
        dispatcher = ModbusProxyDispatcher(client, queue_size=1)
        await dispatcher.start()

        blocker = asyncio.Event()

        async def slow_read(address: int, count: int, device_id: int) -> FakeResponse:
            await blocker.wait()
            return FakeResponse(registers=[address + count + device_id])

        client.read_holding_override = slow_read
        first = asyncio.create_task(
            dispatcher.submit(
                func_code=READ_HOLDING_REGISTERS,
                address=1,
                count=1,
                device_id=1,
            )
        )
        await asyncio.sleep(0)
        pending = asyncio.create_task(
            dispatcher.submit(
                func_code=READ_HOLDING_REGISTERS,
                address=2,
                count=1,
                device_id=1,
            )
        )
        await asyncio.sleep(0)

        with self.assertRaises(ProxyQueueFullError):
            await dispatcher.submit(
                func_code=READ_HOLDING_REGISTERS,
                address=3,
                count=1,
                device_id=1,
            )

        blocker.set()
        self.assertEqual(await first, [3])
        self.assertEqual(await pending, [4])
        await dispatcher.stop()

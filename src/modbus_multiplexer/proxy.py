import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Protocol

from pymodbus.constants import ExcCodes
from pymodbus.exceptions import ConnectionException, ModbusIOException

LOG = logging.getLogger(__name__)

READ_COILS = 0x01
READ_DISCRETE_INPUTS = 0x02
READ_HOLDING_REGISTERS = 0x03
READ_INPUT_REGISTERS = 0x04
BIT_READ_FUNCTIONS = frozenset((READ_COILS, READ_DISCRETE_INPUTS))
SUPPORTED_READ_FUNCTIONS = BIT_READ_FUNCTIONS | frozenset(
    (READ_HOLDING_REGISTERS, READ_INPUT_REGISTERS)
)

ReadResult = list[int] | list[bool]


class ProxyError(Exception):
    """Base proxy error."""


class ProxyQueueFullError(ProxyError):
    """Raised when the RTU request queue is full."""


class UnsupportedFunctionError(ProxyError):
    """Raised when a Modbus function code is not supported."""


class RtuResponse(Protocol):
    registers: list[int]
    bits: list[bool]

    def isError(self) -> bool: ...


class AsyncRtuClient(Protocol):
    async def connect(self) -> bool: ...
    async def close(self) -> None: ...
    async def read_coils(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ) -> RtuResponse: ...
    async def read_discrete_inputs(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ) -> RtuResponse: ...
    async def read_holding_registers(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ) -> RtuResponse: ...
    async def read_input_registers(
        self,
        address: int,
        count: int,
        *,
        device_id: int,
    ) -> RtuResponse: ...


@dataclass(slots=True)
class QueuedReadRequest:
    source: str
    func_code: int
    address: int
    count: int
    device_id: int
    future: asyncio.Future[ReadResult | ExcCodes]
    enqueued_at: float


class ModbusProxyDispatcher:
    """Serialize all RTU access behind a single async worker."""

    def __init__(
        self,
        client: AsyncRtuClient,
        *,
        queue_size: int = 100,
        remote_device_id: int | None = None,
        target: str = "downstream",
    ) -> None:
        self._client = client
        self._queue: asyncio.Queue[QueuedReadRequest | None] = asyncio.Queue(
            maxsize=queue_size
        )
        self._remote_device_id = remote_device_id
        self._target = target
        self._worker_task: asyncio.Task[None] | None = None
        self._started = False

    async def start(self) -> None:
        if self._started:
            return
        connected = await self._client.connect()
        if not connected:
            raise ConnectionError("Failed to connect RTU client")
        self._worker_task = asyncio.create_task(self._worker(), name="rtu-worker")
        self._started = True
        LOG.info("RTU dispatcher started")

    async def stop(self) -> None:
        if not self._started:
            return
        await self._queue.put(None)
        assert self._worker_task is not None
        await self._worker_task
        await self._client.close()
        self._worker_task = None
        self._started = False
        LOG.info("RTU dispatcher stopped")

    async def submit(
        self,
        *,
        source: str = "unknown",
        func_code: int,
        address: int,
        count: int,
        device_id: int,
    ) -> ReadResult | ExcCodes:
        if not self._started:
            raise RuntimeError("Dispatcher has not been started")

        loop = asyncio.get_running_loop()
        future: asyncio.Future[ReadResult | ExcCodes] = loop.create_future()
        request = QueuedReadRequest(
            source=source,
            func_code=func_code,
            address=address,
            count=count,
            device_id=device_id,
            future=future,
            enqueued_at=time.monotonic(),
        )
        try:
            self._queue.put_nowait(request)
        except asyncio.QueueFull as exc:
            raise ProxyQueueFullError("RTU request queue is full") from exc
        return await future

    async def _worker(self) -> None:
        while True:
            request = await self._queue.get()
            try:
                if request is None:
                    return
                result = await self._execute(request)
                if not request.future.cancelled():
                    request.future.set_result(result)
            except Exception as exc:
                if request is not None and not request.future.cancelled():
                    request.future.set_exception(exc)
            finally:
                self._queue.task_done()

    async def _execute(self, request: QueuedReadRequest) -> ReadResult | ExcCodes:
        target_device_id = (
            self._remote_device_id
            if self._remote_device_id is not None
            else request.device_id
        )
        started_at = time.monotonic()
        LOG.debug(
            "Dispatching source=%s target=%s func=%s address=%s count=%s request_device_id=%s target_device_id=%s queue_wait=%.4fs",
            request.source,
            self._target,
            request.func_code,
            request.address,
            request.count,
            request.device_id,
            target_device_id,
            started_at - request.enqueued_at,
        )

        try:
            response = await self._perform_read(
                func_code=request.func_code,
                address=request.address,
                count=request.count,
                device_id=target_device_id,
            )
        except TimeoutError as exc:
            self._log_rtu_failure(
                "RTU timeout",
                request,
                target_device_id,
                started_at,
                exc,
            )
            return ExcCodes.GATEWAY_NO_RESPONSE
        except ModbusIOException as exc:
            self._log_rtu_failure(
                "No usable RTU response",
                request,
                target_device_id,
                started_at,
                exc,
            )
            return ExcCodes.GATEWAY_NO_RESPONSE
        except (ConnectionError, ConnectionException) as exc:
            self._log_rtu_failure(
                "RTU connection failure",
                request,
                target_device_id,
                started_at,
                exc,
            )
            return ExcCodes.GATEWAY_PATH_UNAVIABLE

        duration = time.monotonic() - started_at
        if response.isError():
            code = self._extract_exception_code(response)
            LOG.warning(
                "RTU exception source=%s target=%s func=%s address=%s count=%s device_id=%s code=%s duration=%.4fs",
                request.source,
                self._target,
                request.func_code,
                request.address,
                request.count,
                target_device_id,
                code,
                duration,
            )
            return code

        LOG.info(
            "RTU read source=%s target=%s func=%s address=%s count=%s device_id=%s duration=%.4fs",
            request.source,
            self._target,
            request.func_code,
            request.address,
            request.count,
            target_device_id,
            duration,
        )
        if request.func_code in BIT_READ_FUNCTIONS:
            # Bit responses are padded to a byte boundary; trim to what was asked.
            return list(response.bits[: request.count])
        return list(response.registers)

    def _log_rtu_failure(
        self,
        message: str,
        request: QueuedReadRequest,
        target_device_id: int,
        started_at: float,
        exc: BaseException,
    ) -> None:
        LOG.warning(
            "%s source=%s target=%s func=%s address=%s count=%s request_device_id=%s target_device_id=%s duration=%.4fs error=%s",
            message,
            request.source,
            self._target,
            request.func_code,
            request.address,
            request.count,
            request.device_id,
            target_device_id,
            time.monotonic() - started_at,
            exc,
        )

    async def _perform_read(
        self,
        *,
        func_code: int,
        address: int,
        count: int,
        device_id: int,
    ) -> RtuResponse:
        if func_code == READ_COILS:
            return await self._client.read_coils(
                address=address,
                count=count,
                device_id=device_id,
            )
        if func_code == READ_DISCRETE_INPUTS:
            return await self._client.read_discrete_inputs(
                address=address,
                count=count,
                device_id=device_id,
            )
        if func_code == READ_HOLDING_REGISTERS:
            return await self._client.read_holding_registers(
                address=address,
                count=count,
                device_id=device_id,
            )
        if func_code == READ_INPUT_REGISTERS:
            return await self._client.read_input_registers(
                address=address,
                count=count,
                device_id=device_id,
            )
        raise UnsupportedFunctionError(f"Unsupported function code: {func_code}")

    @staticmethod
    def _extract_exception_code(response: object) -> ExcCodes:
        exception_code = getattr(response, "exception_code", None)
        if exception_code is None:
            return ExcCodes.DEVICE_FAILURE
        try:
            return ExcCodes(exception_code)
        except ValueError:
            return ExcCodes.DEVICE_FAILURE


class ProxyDeviceContext:
    """Expose RTU-backed reads through the PyModbus datastore interface."""

    def __init__(
        self,
        dispatcher: ModbusProxyDispatcher,
        *,
        source: str = "unknown",
        response_delay: float | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        self._source = source
        self._response_delay = response_delay

    async def async_getValues(
        self,
        func_code: int,
        address: int,
        count: int = 1,
        *,
        device_id: int = 1,
    ) -> ReadResult | ExcCodes:
        if count <= 0:
            return ExcCodes.ILLEGAL_VALUE
        if func_code not in SUPPORTED_READ_FUNCTIONS:
            return ExcCodes.ILLEGAL_FUNCTION

        try:
            result = await self._dispatcher.submit(
                source=self._source,
                func_code=func_code,
                address=address,
                count=count,
                device_id=device_id,
            )
            if self._response_delay is not None:
                await asyncio.sleep(self._response_delay)
            return result
        except ProxyQueueFullError:
            LOG.warning(
                "Rejecting request because the RTU queue is full source=%s",
                self._source,
            )
            return ExcCodes.DEVICE_BUSY
        except TimeoutError:
            LOG.warning(
                "Timed out waiting for RTU response source=%s",
                self._source,
            )
            return ExcCodes.GATEWAY_NO_RESPONSE
        except ModbusIOException:
            LOG.warning("No usable RTU response source=%s", self._source)
            return ExcCodes.GATEWAY_NO_RESPONSE
        except ConnectionError:
            LOG.warning("RTU connection failure source=%s", self._source)
            return ExcCodes.GATEWAY_PATH_UNAVIABLE
        except ConnectionException:
            LOG.warning("RTU connection failure source=%s", self._source)
            return ExcCodes.GATEWAY_PATH_UNAVIABLE
        except UnsupportedFunctionError:
            return ExcCodes.ILLEGAL_FUNCTION
        except Exception:
            LOG.exception("Unexpected RTU proxy failure source=%s", self._source)
            return ExcCodes.DEVICE_FAILURE

    async def async_setValues(
        self,
        func_code: int,
        address: int,
        values: list[int] | list[bool],
        *,
        device_id: int = 1,
    ) -> ExcCodes:
        del device_id  # unused

        LOG.warning(
            "Write function rejected source=%s func=%s address=%s values=%s",
            self._source,
            func_code,
            address,
            values,
        )
        return ExcCodes.ILLEGAL_FUNCTION

# AGENT.md

## Purpose

This repository implements a Modbus TCP to Modbus RTU proxy in Python using PyModbus.

Current design:

- multiple Modbus TCP clients can connect concurrently
- all RTU traffic is funneled through a single async queue and one worker
- the proxy currently supports read-only forwarding for function codes `0x01`, `0x02`, `0x03` and `0x04`
- writes are intentionally rejected with `ILLEGAL_FUNCTION`

The most important invariant is:

`Never allow more than one in-flight RTU request at a time.`

## Code Layout

- [`src/modbus_multiplexer/proxy.py`](src/modbus_multiplexer/proxy.py): core serialization logic, queueing, exception mapping, datastore-facing context
- [`src/modbus_multiplexer/pymodbus_runtime.py`](src/modbus_multiplexer/pymodbus_runtime.py): PyModbus integration, serial client adapter, TCP server startup
- [`src/modbus_multiplexer/config.py`](src/modbus_multiplexer/config.py): immutable runtime configuration
- [`src/modbus_multiplexer/__main__.py`](src/modbus_multiplexer/__main__.py): CLI entrypoint
- [`tests/test_proxy.py`](tests/test_proxy.py): unit coverage for serialization and error handling

## Architectural Rules

1. Keep RTU access serialized through `ModbusProxyDispatcher`.
2. Do not call the RTU client directly from TCP-facing code.
3. Preserve the incoming Modbus TCP unit id unless `remote_device_id` is explicitly configured.
4. Prefer extending the dispatcher and datastore context over adding ad hoc logic in the CLI or runtime adapter.
5. If adding support for new Modbus function codes, update both the dispatcher logic and the tests in the same change.

## Current Behavior

- `ProxyDeviceContext.async_getValues()` accepts only `0x01`, `0x02`, `0x03` and `0x04`
- queue saturation maps to `DEVICE_BUSY`
- RTU timeouts map to `GATEWAY_NO_RESPONSE`
- RTU connection failures map to `GATEWAY_PATH_UNAVIABLE`
- unexpected failures map to `DEVICE_FAILURE`
- RTU exception responses are forwarded by exception code

## Extension Guidance

When adding new functionality:

- add protocol behavior in [`proxy.py`](src/modbus_multiplexer/proxy.py) first
- keep PyModbus-specific code isolated in [`pymodbus_runtime.py`](src/modbus_multiplexer/pymodbus_runtime.py)
- prefer small typed adapters and protocols so core logic remains testable without live PyModbus imports
- add unit tests before or alongside runtime wiring

If adding write support:

- verify the ABB B23 register map and write semantics first
- decide how to handle multi-client write contention explicitly
- extend `ProxyDeviceContext.async_setValues()` rather than bypassing it

If adding timeouts or backpressure behavior:

- keep failure mapping explicit and deterministic
- avoid unbounded queues
- log queue wait time and RTU execution time for debugging

## Testing Expectations

Before finishing changes, run:

```bash
env UV_CACHE_DIR=/tmp/uv-cache UV_TOOL_DIR=/tmp/uv-tools UV_PROJECT_ENVIRONMENT=/tmp/modbus-multiplexer-venv uv run ruff check --fix
env UV_CACHE_DIR=/tmp/uv-cache UV_TOOL_DIR=/tmp/uv-tools UV_PROJECT_ENVIRONMENT=/tmp/modbus-multiplexer-venv uv run ruff format
env UV_CACHE_DIR=/tmp/uv-cache UV_TOOL_DIR=/tmp/uv-tools UV_PROJECT_ENVIRONMENT=/tmp/modbus-multiplexer-venv uv run ty check
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The `uv` environment variables matter in this workspace because default cache and environment locations may not be writable inside the sandbox.

## Known Gaps

- no integration test against a live PyModbus server/client stack yet
- no simulator-backed end-to-end test yet
- no write-function support
- README is still effectively empty

## Working Style

- keep changes minimal and typed
- avoid broad refactors unless they remove a concrete constraint
- preserve the queue/worker model unless there is a very strong reason to change it
- treat Modbus exception mapping and unit-id forwarding as externally visible behavior

# Modbus TCP, RTU-over-TCP, or RTU to RTU Proxy

An async Python proxy that accepts Modbus TCP, Modbus RTU-over-TCP, and optionally Modbus RTU on a second serial interface, then forwards supported requests to a Modbus RTU bus through one serialized worker. The current implementation is read-only and supports Modbus function codes `0x03` (Read Holding Registers) and `0x04` (Read Input Registers).

## QuickStart

### 1. Install dependencies

```bash
uv sync
```

This project depends on `pymodbus[serial]`, so serial support is included.

### 2. Start the proxy

```bash
uv run modbus-multiplexer \
  --serial-port /dev/ttyUSB0 \
  --baudrate 9600 \
  --parity N \
  --stopbits 1 \
  --tcp-protocol tcp \
  --tcp-host 0.0.0.0 \
  --tcp-port 5020
```

Example with a fixed RTU unit id:

```bash
uv run modbus-multiplexer \
  --serial-port /dev/ttyUSB0 \
  --remote-device-id 1
```

Example for clients that send Modbus RTU frames over a TCP socket:

```bash
uv run modbus-multiplexer \
  --serial-port /dev/ttyUSB0 \
  --tcp-protocol rtu-over-tcp \
  --tcp-port 502
```

Example with both a TCP listener for `evcc` and a second serial listener for a Cerbo GX:

```bash
uv run modbus-multiplexer \
  --serial-port /dev/ttyUSB0 \
  --tcp-protocol rtu-over-tcp \
  --tcp-port 502 \
  --listen-serial-port /dev/ttyUSB1 \
  --listen-baudrate 9600 \
  --listen-parity N \
  --listen-stopbits 1
```

If `--remote-device-id` is not provided, the proxy forwards the incoming client unit id to the RTU side.

### 3. Point your client at the proxy

Use:

- host: the machine running this service
- port: `5020` by default
- protocol: `tcp` by default, or `rtu-over-tcp` when `--tcp-protocol rtu-over-tcp` is set
- optional upstream serial listener: disabled unless `--listen-serial-port` is set
- function codes: `0x03` and `0x04`

### 4. Run checks

```bash
uv run ruff check --fix
uv run ruff format
uv run ty check
uv run pytest
```

## Learn More

### Usage

The CLI entrypoint is implemented in [`src/modbus_multiplexer/__main__.py`](src/modbus_multiplexer/__main__.py).

Available options:

- `--serial-port`: serial device path, required
- `--baudrate`: serial baud rate, default `9600`
- `--bytesize`: serial byte size, default `8`
- `--parity`: serial parity, default `N`
- `--stopbits`: serial stop bits, default `1`
- `--timeout`: RTU request timeout in seconds, default `1.0`
- `--tcp-host`: TCP listen address, default `0.0.0.0`
- `--tcp-port`: TCP listen port, default `5020`
- `--tcp-protocol`: incoming protocol on the TCP listener, `tcp` or `rtu-over-tcp`, default `tcp`
- `--listen-serial-port`: optional incoming Modbus RTU serial listener port
- `--listen-baudrate`: baud rate for the optional serial listener, default `9600`
- `--listen-bytesize`: byte size for the optional serial listener, default `8`
- `--listen-parity`: parity for the optional serial listener, default `N`
- `--listen-stopbits`: stop bits for the optional serial listener, default `1`
- `--listen-timeout`: timeout for the optional serial listener, default `1.0`
- `--queue-size`: maximum pending RTU requests, default `100`
- `--remote-device-id`: optional fixed RTU unit id
- `--connect-retries`: PyModbus serial reconnect retries, default `3`
- `--log-level`: logging level, default `INFO`

Current limitations:

- only read functions `0x03` and `0x04` are forwarded
- write requests are rejected
- no end-to-end simulator or hardware integration test is included yet

### Implementation

The main design goal is protecting the RTU bus from concurrent access. Multiple upstream clients may talk to the proxy at once over TCP and, optionally, a second RS-485 interface, but all downstream RTU requests are serialized through a bounded queue and one async worker.

Key modules:

- [`src/modbus_multiplexer/proxy.py`](src/modbus_multiplexer/proxy.py): queueing, dispatch, exception mapping, datastore-facing proxy context
- [`src/modbus_multiplexer/pymodbus_runtime.py`](src/modbus_multiplexer/pymodbus_runtime.py): PyModbus TCP/serial server and RTU client wiring
- [`src/modbus_multiplexer/config.py`](src/modbus_multiplexer/config.py): runtime configuration dataclasses
- [`tests/test_proxy.py`](tests/test_proxy.py): unit tests for serialization and failure behavior

Request flow:

1. a Modbus TCP, RTU-over-TCP, or optional serial RTU client sends a read request
2. the corresponding PyModbus listener decodes the request and passes datastore access into the proxy context
3. the proxy context enqueues the request for the RTU worker
4. the worker performs exactly one RTU operation at a time
5. registers or Modbus exception codes are returned to the upstream client

Error handling behavior:

- full queue: `DEVICE_BUSY`
- timeout: `GATEWAY_NO_RESPONSE`
- RTU connection failure: `GATEWAY_PATH_UNAVIABLE`
- unsupported function: `ILLEGAL_FUNCTION`
- unexpected internal error: `DEVICE_FAILURE`

### Development Notes

The implementation guidance for future changes is documented in [`AGENT.md`](AGENT.md).

### AI Disclosure

All code in this project was generated with AI assistance and then reviewed by a human maintainer.

import argparse
import asyncio
from collections.abc import Sequence

from .config import ListenerSerialConfig, ProxyConfig, SerialConfig, TcpConfig


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run a Modbus server over TCP that forwards supported read requests "
            "to a Modbus RTU bus through one serialized worker."
        )
    )
    parser.add_argument(
        "--serial-port",
        required=True,
        help="Serial device path used for the RS-485 / Modbus RTU connection.",
    )
    parser.add_argument(
        "--baudrate",
        type=int,
        default=9600,
        help="Serial baud rate for the RTU device.",
    )
    parser.add_argument(
        "--bytesize",
        type=int,
        default=8,
        help="Number of data bits per serial character.",
    )
    parser.add_argument(
        "--parity",
        default="N",
        help="Serial parity mode, usually N, E, or O.",
    )
    parser.add_argument(
        "--stopbits",
        type=int,
        default=1,
        help="Number of serial stop bits.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=1.0,
        help="Maximum time in seconds to wait for an RTU response.",
    )
    parser.add_argument(
        "--tcp-host",
        default="0.0.0.0",
        help="TCP listen address for incoming network Modbus clients.",
    )
    parser.add_argument(
        "--tcp-port",
        type=int,
        default=5020,
        help="TCP listen port for incoming network Modbus clients.",
    )
    parser.add_argument(
        "--tcp-protocol",
        choices=("tcp", "rtu-over-tcp"),
        default="tcp",
        help=(
            "Protocol to accept on the TCP listener: standard Modbus TCP "
            "or Modbus RTU frames over TCP."
        ),
    )
    parser.add_argument(
        "--listen-serial-port",
        help=(
            "Optional second RS-485 interface that accepts incoming Modbus RTU "
            "requests from an upstream serial client."
        ),
    )
    parser.add_argument(
        "--listen-baudrate",
        type=int,
        default=9600,
        help="Baud rate for the optional incoming serial listener.",
    )
    parser.add_argument(
        "--listen-bytesize",
        type=int,
        default=8,
        help="Number of data bits for the optional incoming serial listener.",
    )
    parser.add_argument(
        "--listen-parity",
        default="N",
        help="Parity mode for the optional incoming serial listener.",
    )
    parser.add_argument(
        "--listen-stopbits",
        type=int,
        default=1,
        help="Stop bits for the optional incoming serial listener.",
    )
    parser.add_argument(
        "--listen-timeout",
        type=float,
        default=1.0,
        help="Read timeout in seconds for the optional incoming serial listener.",
    )
    parser.add_argument(
        "--queue-size",
        type=int,
        default=100,
        help="Maximum number of pending RTU requests waiting for the worker.",
    )
    parser.add_argument(
        "--remote-device-id",
        type=int,
        default=None,
        help=(
            "Fixed RTU unit id to use for all forwarded requests. "
            "If omitted, the incoming TCP unit id is forwarded."
        ),
    )
    parser.add_argument(
        "--connect-retries",
        type=int,
        default=3,
        help="Number of RTU reconnect retries handled by PyModbus.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Python logging level, for example DEBUG, INFO, WARNING, or ERROR.",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> ProxyConfig:
    args = build_parser().parse_args(argv)
    listener_serial = None
    if args.listen_serial_port:
        listener_serial = ListenerSerialConfig(
            port=args.listen_serial_port,
            baudrate=args.listen_baudrate,
            bytesize=args.listen_bytesize,
            parity=args.listen_parity,
            stopbits=args.listen_stopbits,
            timeout=args.listen_timeout,
        )

    return ProxyConfig(
        serial=SerialConfig(
            port=args.serial_port,
            baudrate=args.baudrate,
            bytesize=args.bytesize,
            parity=args.parity,
            stopbits=args.stopbits,
            timeout=args.timeout,
        ),
        tcp=TcpConfig(
            host=args.tcp_host,
            port=args.tcp_port,
            protocol=args.tcp_protocol,
        ),
        listener_serial=listener_serial,
        queue_size=args.queue_size,
        remote_device_id=args.remote_device_id,
        log_level=args.log_level,
        connect_retries=args.connect_retries,
    )


def main() -> None:
    config = parse_args()

    from .pymodbus_runtime import serve_proxy

    asyncio.run(serve_proxy(config))


if __name__ == "__main__":
    main()

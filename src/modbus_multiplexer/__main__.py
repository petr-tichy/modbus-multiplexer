import argparse
import asyncio
from collections.abc import Sequence

from .config import ProxyConfig, load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run Modbus listeners that forward supported read requests to one "
            "Modbus RTU bus through one serialized worker."
        )
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the YAML configuration file.",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> ProxyConfig:
    args = build_parser().parse_args(argv)
    return load_config(args.config)


def main() -> None:
    config = parse_args()

    from .pymodbus_runtime import serve_proxy

    asyncio.run(serve_proxy(config))


if __name__ == "__main__":
    main()

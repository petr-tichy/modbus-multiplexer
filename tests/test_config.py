import tempfile
import textwrap
import unittest
from pathlib import Path

from modbus_multiplexer.__main__ import parse_args
from modbus_multiplexer.config import (
    ConfigError,
    SerialListenerConfig,
    TcpListenerConfig,
    parse_config,
)


class ConfigParsingTests(unittest.TestCase):
    def test_parse_config_supports_multiple_listener_types(self) -> None:
        config = parse_config(
            {
                "version": 1,
                "logging": {"level": "DEBUG", "frame_checks": True},
                "queue": {"size": 25},
                "timing": {"response_delay": 0.02},
                "downstream_options": {
                    "connect_retries": 5,
                    "remote_device_id": 7,
                },
                "downstream": {
                    "port": "/dev/ttyUSB0",
                    "baudrate": 19200,
                    "parity": "E",
                },
                "listeners": [
                    {
                        "name": "tcp",
                        "type": "tcp",
                        "host": "127.0.0.1",
                        "port": 1502,
                        "protocol": "rtu-over-tcp",
                    },
                    {
                        "name": "serial",
                        "type": "serial",
                        "port": "/dev/ttyUSB1",
                    },
                ],
            }
        )

        self.assertEqual(config.downstream.port, "/dev/ttyUSB0")
        self.assertEqual(config.downstream.baudrate, 19200)
        self.assertEqual(config.downstream.parity, "E")
        self.assertEqual(config.queue_size, 25)
        self.assertEqual(config.connect_retries, 5)
        self.assertEqual(config.remote_device_id, 7)
        self.assertEqual(config.response_delay, 0.02)
        self.assertEqual(config.log_level, "DEBUG")
        self.assertTrue(config.log_frame_checks)

        tcp = config.listeners[0]
        serial = config.listeners[1]
        assert isinstance(tcp, TcpListenerConfig)
        assert isinstance(serial, SerialListenerConfig)
        self.assertEqual(tcp.protocol, "rtu-over-tcp")
        self.assertEqual(serial.port, "/dev/ttyUSB1")

    def test_parse_config_rejects_duplicate_tcp_addresses(self) -> None:
        with self.assertRaisesRegex(ConfigError, "Duplicate TCP listener address"):
            parse_config(
                {
                    "downstream": {"port": "/dev/ttyUSB0"},
                    "listeners": [
                        {"name": "a", "type": "tcp", "port": 5020},
                        {"name": "b", "type": "tcp", "port": 5020},
                    ],
                }
            )

    def test_parse_config_rejects_serial_listener_on_downstream_port(self) -> None:
        with self.assertRaisesRegex(ConfigError, "reuses downstream port"):
            parse_config(
                {
                    "downstream": {"port": "/dev/ttyUSB0"},
                    "listeners": [
                        {
                            "name": "serial",
                            "type": "serial",
                            "port": "/dev/ttyUSB0",
                        },
                    ],
                }
            )

    def test_parse_args_loads_yaml_config_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.yaml"
            config_path.write_text(
                textwrap.dedent(
                    """
                    version: 1
                    downstream:
                      port: /dev/ttyUSB0
                    listeners:
                      - name: tcp
                        type: tcp
                    """
                )
            )

            config = parse_args(["--config", str(config_path)])

        self.assertEqual(config.downstream.port, "/dev/ttyUSB0")
        self.assertEqual(len(config.listeners), 1)
        self.assertFalse(config.log_frame_checks)
        self.assertIsNone(config.response_delay)

    def test_parse_config_rejects_non_boolean_frame_checks(self) -> None:
        with self.assertRaisesRegex(ConfigError, "logging.frame_checks"):
            parse_config(
                {
                    "logging": {"frame_checks": "true"},
                    "downstream": {"port": "/dev/ttyUSB0"},
                    "listeners": [{"name": "tcp", "type": "tcp"}],
                }
            )

    def test_parse_config_rejects_negative_response_delay(self) -> None:
        with self.assertRaisesRegex(ConfigError, "timing.response_delay"):
            parse_config(
                {
                    "timing": {"response_delay": -0.1},
                    "downstream": {"port": "/dev/ttyUSB0"},
                    "listeners": [{"name": "tcp", "type": "tcp"}],
                }
            )

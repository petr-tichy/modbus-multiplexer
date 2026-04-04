import unittest

from modbus_multiplexer.__main__ import parse_args


class CliParsingTests(unittest.TestCase):
    def test_parse_args_defaults_to_modbus_tcp(self) -> None:
        config = parse_args(["--serial-port", "/dev/ttyUSB0"])

        self.assertEqual(config.tcp.protocol, "tcp")
        self.assertIsNone(config.listener_serial)

    def test_parse_args_can_select_rtu_over_tcp(self) -> None:
        config = parse_args(
            [
                "--serial-port",
                "/dev/ttyUSB0",
                "--tcp-protocol",
                "rtu-over-tcp",
            ]
        )

        self.assertEqual(config.tcp.protocol, "rtu-over-tcp")

    def test_parse_args_can_enable_serial_listener(self) -> None:
        config = parse_args(
            [
                "--serial-port",
                "/dev/ttyUSB1",
                "--listen-serial-port",
                "/dev/ttyUSB0",
                "--listen-baudrate",
                "19200",
                "--listen-parity",
                "E",
            ]
        )

        assert config.listener_serial is not None
        self.assertEqual(config.listener_serial.port, "/dev/ttyUSB0")
        self.assertEqual(config.listener_serial.baudrate, 19200)
        self.assertEqual(config.listener_serial.parity, "E")

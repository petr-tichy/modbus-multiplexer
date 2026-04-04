import unittest

from modbus_multiplexer.__main__ import parse_args


class CliParsingTests(unittest.TestCase):
    def test_parse_args_defaults_to_modbus_tcp(self) -> None:
        config = parse_args(["--serial-port", "/dev/ttyUSB0"])

        self.assertEqual(config.tcp.protocol, "tcp")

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

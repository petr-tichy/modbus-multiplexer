import logging
import unittest

from modbus_multiplexer.pymodbus_runtime import (
    SuppressPymodbusMissedFrameChecks,
    _configure_logging,
)


class SuppressPymodbusMissedFrameChecksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.filter = SuppressPymodbusMissedFrameChecks()

    def test_suppresses_pymodbus_frame_check_debug_logs(self) -> None:
        record = logging.LogRecord(
            name="pymodbus.framer.rtu",
            level=logging.DEBUG,
            pathname="",
            lineno=0,
            msg="Frame check failed, possible garbage after frame, testing..",
            args=(),
            exc_info=None,
        )

        self.assertFalse(self.filter.filter(record))

    def test_keeps_other_pymodbus_debug_logs(self) -> None:
        record = logging.LogRecord(
            name="pymodbus.framer.rtu",
            level=logging.DEBUG,
            pathname="",
            lineno=0,
            msg="Short frame: 01 wait for more data",
            args=(),
            exc_info=None,
        )

        self.assertTrue(self.filter.filter(record))

    def test_keeps_project_debug_logs(self) -> None:
        record = logging.LogRecord(
            name="modbus_multiplexer.proxy",
            level=logging.DEBUG,
            pathname="",
            lineno=0,
            msg="Dispatching source=upstream",
            args=(),
            exc_info=None,
        )

        self.assertTrue(self.filter.filter(record))


class ConfigureLoggingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pymodbus_logger = logging.getLogger("pymodbus.logging")
        self.original_logger_filters = list(self.pymodbus_logger.filters)
        self.original_root_handlers = list(logging.getLogger().handlers)

    def tearDown(self) -> None:
        self.pymodbus_logger.filters = self.original_logger_filters
        logging.getLogger().handlers = self.original_root_handlers

    def test_configure_logging_suppresses_frame_checks_by_default(self) -> None:
        _configure_logging("DEBUG", frame_checks=False)

        self.assertTrue(
            any(
                isinstance(log_filter, SuppressPymodbusMissedFrameChecks)
                for log_filter in self.pymodbus_logger.filters
            )
        )

    def test_configure_logging_allows_frame_checks_when_enabled(self) -> None:
        _configure_logging("DEBUG", frame_checks=False)

        _configure_logging("DEBUG", frame_checks=True)

        self.assertFalse(
            any(
                isinstance(log_filter, SuppressPymodbusMissedFrameChecks)
                for log_filter in self.pymodbus_logger.filters
            )
        )

"""
    Regression tests for ``establish_connectivity`` of the serial coordinator couplings, which
    reports no errors and no scan results.  A chained assignment in the method used to raise a
    ``ValueError`` on every call.
"""

from ccai.testbase import verification

from ccai.landscaping.coordinators.serial.serialcoordinatorcouplingbase import SerialCoordinatorCouplingBase
from ccai.landscaping.coordinators.serial.tcp.tcpserialcoordinatorcoupling import TcpSerialCoordinatorCoupling


def test_serial_coupling_base_establish_connectivity_returns_empty_results() -> None:
    config_errors, scan_results = SerialCoordinatorCouplingBase.establish_connectivity()

    verification.assert_equal(config_errors, [])
    verification.assert_equal(scan_results, {})
    return


def test_tcp_serial_coupling_establish_connectivity_returns_empty_results() -> None:
    config_errors, scan_results = TcpSerialCoordinatorCoupling.establish_connectivity(allow_missing_devices=True)

    verification.assert_equal(config_errors, [])
    verification.assert_equal(scan_results, {})
    return

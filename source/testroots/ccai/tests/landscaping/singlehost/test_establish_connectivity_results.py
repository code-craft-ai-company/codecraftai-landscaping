"""
    Regression tests for :meth:`LandscapeOperationalLayer.establish_connectivity` (D41 addendum, D42):
    a coordinator reports a declared device that is not there as a :class:`DeviceNotFoundResult`,
    which raises a :class:`ConfigurationError`; a device that failed (the 6-tuple result convention)
    raises a ``RuntimeError``; when both occur the ``ConfigurationError`` wins and lists both;
    ``allow_missing_devices`` logs both instead.
"""

from typing import Any, Dict, List
from unittest.mock import MagicMock

from ccai.testbase import verification

from ccai.errors.exceptions import ConfigurationError

from ccai.landscaping.coordinatorbase import DeviceNotFoundResult
from ccai.landscaping.landscapeparameters import LandscapeActivationParams
from ccai.landscaping.layers.landscapeoperationallayer import LandscapeOperationalLayer


class _ResultCoordinator:
    """
        Coordinator stand-in that returns fixed connectivity results.
    """

    def __init__(self, results: List[Any]) -> None:
        """
            :param results: The results that 'establish_connectivity' returns.
        """
        self._results = results
        return

    def establish_connectivity(self, activation_params: LandscapeActivationParams) -> List[Any]:
        """
            :returns: The fixed results.
        """
        return self._results


def _build_operational_layer(devices: Dict[str, Any], services: Dict[str, Any] = None) -> LandscapeOperationalLayer:
    """
        Builds an operational layer over a mock landscape whose integration layer has the given
        device and service coordinators.

        :param devices: The device coordinator table.
        :param services: The service coordinator table.

        :returns: The operational layer.
    """
    fake_integ = MagicMock()
    fake_integ.coordinators_for_services = services if services is not None else {}
    fake_integ.coordinators_for_power = {}
    fake_integ.coordinators_for_serial = {}
    fake_integ.coordinators_for_devices = devices

    fake_lscape = MagicMock()
    fake_lscape.layer_integration = fake_integ

    layer = object.__new__(LandscapeOperationalLayer)
    layer._lscape_ref = lambda: fake_lscape
    layer.logger = MagicMock()

    return layer


def _call_and_capture(layer: LandscapeOperationalLayer, activation_params: LandscapeActivationParams) -> Any:
    """
        :returns: The exception raised by 'establish_connectivity', or ``None``.
    """
    raised_error = None
    try:
        layer.establish_connectivity(activation_params)
    except (ConfigurationError, RuntimeError) as err:
        raised_error = err
    return raised_error


UPNP_KEY = "apod:devices:deviceType:network/upnp"
SSH_KEY = "apod:devices:deviceType:network/ssh"


def test_declared_device_not_found_raises_configurationerror_naming_device_and_coordinator() -> None:
    coord = _ResultCoordinator([DeviceNotFoundResult("uuid-kitchen-tv", None, "not answered to M-SEARCH")])
    layer = _build_operational_layer({UPNP_KEY: coord})

    raised_error = _call_and_capture(layer, LandscapeActivationParams())

    verification.assert_equal(type(raised_error), ConfigurationError)

    err_text = str(raised_error)
    verification.assert_equal("uuid-kitchen-tv" in err_text, True)
    verification.assert_equal(UPNP_KEY in err_text, True)
    verification.assert_equal("_ResultCoordinator" in err_text, True)
    verification.assert_equal("declares devices that were not found" in err_text, True)
    verification.assert_equal("FAILURES:" in err_text, False)
    return


def test_failed_devices_raise_runtimeerror_as_before() -> None:
    coord = _ResultCoordinator([
        ("host-a", "10.0.0.1", None, None, None, OSError("No route to host")),
        ("host-b", "10.0.0.2", 1, [], ["boom"], None),
        ("host-c", "10.0.0.3", False, None, None, None),
        ("host-ok", "10.0.0.4", 0, ["It Works"], [], None),
        ("host-ok2", "10.0.0.5", True, None, None, None),
    ])
    layer = _build_operational_layer({SSH_KEY: coord})

    raised_error = _call_and_capture(layer, LandscapeActivationParams())

    verification.assert_equal(type(raised_error), RuntimeError)

    err_text = str(raised_error)
    verification.assert_equal("Errors encountered while establishing connectivity with the landscape." in err_text, True)
    verification.assert_equal("host-a" in err_text and "host-b" in err_text and "host-c" in err_text, True)
    verification.assert_equal("host-ok" in err_text, False)
    return


def test_not_found_and_failed_raise_configurationerror_listing_both() -> None:
    upnp_coord = _ResultCoordinator([DeviceNotFoundResult("uuid-missing")])
    ssh_coord = _ResultCoordinator([("host-down", "10.0.0.9", None, None, None, TimeoutError("timed out"))])
    svc_coord = _ResultCoordinator([("svc-bad", "10.0.0.10", 2, [], ["denied"], None)])
    layer = _build_operational_layer({SSH_KEY: ssh_coord, UPNP_KEY: upnp_coord}, services={"svc": svc_coord})

    raised_error = _call_and_capture(layer, LandscapeActivationParams())

    verification.assert_equal(type(raised_error), ConfigurationError)

    err_text = str(raised_error)
    verification.assert_equal("NOT FOUND:" in err_text, True)
    verification.assert_equal("uuid-missing" in err_text, True)
    verification.assert_equal("FAILURES:" in err_text, True)
    verification.assert_equal("host-down" in err_text, True)
    verification.assert_equal("svc-bad" in err_text, True)
    return


def test_allow_missing_devices_logs_not_found_and_failed() -> None:
    upnp_coord = _ResultCoordinator([DeviceNotFoundResult("uuid-missing")])
    ssh_coord = _ResultCoordinator([("host-down", "10.0.0.9", None, None, None, TimeoutError("timed out"))])
    layer = _build_operational_layer({SSH_KEY: ssh_coord, UPNP_KEY: upnp_coord})

    raised_error = _call_and_capture(layer, LandscapeActivationParams(allow_missing_devices=True))

    verification.assert_equal(raised_error, None)
    verification.assert_equal(layer.logger.error.call_count, 1)

    logged_text = layer.logger.error.call_args[0][0]
    verification.assert_equal("uuid-missing" in logged_text, True)
    verification.assert_equal("host-down" in logged_text, True)
    return


def test_all_devices_found_and_working_raises_nothing() -> None:
    coord = _ResultCoordinator([("host-ok", "10.0.0.4", 0, ["It Works"], [], None)])
    layer = _build_operational_layer({SSH_KEY: coord})

    raised_error = _call_and_capture(layer, LandscapeActivationParams())

    verification.assert_equal(raised_error, None)
    verification.assert_equal(layer.logger.error.call_count, 0)
    return

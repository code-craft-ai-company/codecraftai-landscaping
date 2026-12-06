"""
    Regression tests for the control extensions that the :class:`DliPowerCoordinator`
    creates for the outlets of a power switch.

    The coordinator is built with ``object.__new__`` and only the attributes that
    ``get_control_extensions`` touches are seeded.  Nothing is sent to a power switch,
    the REST client only talks to the switch when an outlet is switched.

      * the REST client of a switch stays alive for as long as the coordinator does,
        the control extensions only hold a weak reference to it;
      * the outlets are numbered 1 to 8 in the landscape and 0 to 7 by the REST api;
      * the url scheme of a switch is read from its service configuration, https by default;
      * the certificate of a switch is verified unless its service configuration opts out
        with 'verify_certificate: false'.
"""

from typing import Any, Dict, List, Optional, Tuple

import gc
import threading

from ccai.testbase import verification

from ccai.errors.exceptions import ConfigurationError

from ccai.credentials.basiccredential import BasicCredential

from ccai.landscaping.services.power.dlipower.dlipowercoordinator import DliPowerCoordinator


class _PowerSwitchService:
    """
        A stand-in for the landscape service of a power switch.
    """

    def __init__(self, host: str, service_config: Optional[dict] = None) -> None:
        """
            Creates the stand-in for a power switch with one basic credential.

            :param host: The host name of the power switch.
            :param service_config: The service configuration of the power switch.
        """
        self.host = host
        self.ipaddr = "127.0.0.1"
        self.service_config = service_config if service_config is not None else {}
        self.credentials = {
            "pdu-admin": BasicCredential(identifier="pdu-admin", categories=["basic"], username="admin", password="not-a-secret")
        }
        return


def _build_coordinator(services: List[_PowerSwitchService]) -> DliPowerCoordinator:
    """
        Builds a minimally-initialised :class:`DliPowerCoordinator` that manages the services given.

        :param services: The power switch services that are the children of the coordinator.

        :returns: A test-ready :class:`DliPowerCoordinator` instance.
    """
    coordinator = object.__new__(DliPowerCoordinator)

    coordinator._coord_lock = threading.RLock()
    coordinator._cl_children = {}
    for svc in services:
        coordinator._cl_children[svc.host] = svc

    coordinator._cl_control_extensions = {}
    coordinator._cl_clients = {}

    return coordinator


def _extensions_by_key(extensions: List[Tuple[str, Any]]) -> Dict[str, Any]:
    """
        Creates a table of the control extensions from the list that the coordinator returns.

        :param extensions: The list of control key and control extension tuples.

        :returns: A dictionary of the control extensions by their control key.
    """
    table = {}
    for control_key, ext in extensions:
        table[control_key] = ext
    return table


def test_control_extensions_keep_their_rest_client_alive() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1")])

    extensions = coordinator.get_control_extensions()

    # Anything that is only weakly referenced is gone after a collection
    gc.collect()

    verification.assert_equal(len(extensions), 8)
    for _, ext in extensions:
        verification.assert_true(ext.client is not None)
    return


def test_control_extensions_of_a_switch_share_one_rest_client() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1"), _PowerSwitchService("pdu-2")])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client_one_a = extensions["power: outlet=1 server='pdu-1'"].client
    client_one_b = extensions["power: outlet=8 server='pdu-1'"].client
    client_two = extensions["power: outlet=1 server='pdu-2'"].client

    verification.assert_true(client_one_a is client_one_b)
    verification.assert_true(client_one_a is not client_two)
    return


def test_a_second_call_returns_the_same_control_extensions() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1")])

    first = _extensions_by_key(coordinator.get_control_extensions())
    gc.collect()
    second = _extensions_by_key(coordinator.get_control_extensions())

    verification.assert_equal(sorted(first.keys()), sorted(second.keys()))
    for control_key, ext in first.items():
        verification.assert_true(second[control_key] is ext)
        verification.assert_true(ext.client is not None)
    return


def test_landscape_outlet_numbers_map_to_the_zero_based_rest_index() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1")])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    expected_keys = ["power: outlet={} server='pdu-1'".format(outlet) for outlet in range(1, 9)]
    verification.assert_equal(sorted(extensions.keys()), sorted(expected_keys))

    # The outlet that is labeled 1 on the unit is index 0 of the REST api, and 8 is index 7
    for outlet in range(1, 9):
        ext = extensions["power: outlet={} server='pdu-1'".format(outlet)]
        verification.assert_equal(ext._index, outlet - 1)
        verification.assert_equal(ext.control_info["outlet"], outlet)
    return


def test_the_scheme_defaults_to_https_on_port_443() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1")])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client = extensions["power: outlet=1 server='pdu-1'"].client
    verification.assert_true(client._host_url.startswith("https://pdu-1:443"))
    return


def test_the_certificate_is_verified_by_default() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1")])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client = extensions["power: outlet=1 server='pdu-1'"].client
    verification.assert_equal(client._verify_certificate, True)
    return


def test_verify_certificate_false_is_passed_to_the_rest_client() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"verify_certificate": False})])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client = extensions["power: outlet=1 server='pdu-1'"].client
    verification.assert_true(client._host_url.startswith("https://pdu-1:443"))
    verification.assert_equal(client._verify_certificate, False)
    return


def test_a_verify_certificate_that_is_not_a_boolean_is_a_configuration_error() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"verify_certificate": "no"})])

    raised = None
    try:
        coordinator.get_control_extensions()
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("verify_certificate" in str(raised))
    return


def test_scheme_http_is_the_explicit_opt_out_on_port_80() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"scheme": "http"})])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client = extensions["power: outlet=1 server='pdu-1'"].client
    verification.assert_true(client._host_url.startswith("http://pdu-1:80"))
    return


def test_establish_connectivity_rejects_a_bad_verify_certificate() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"verify_certificate": "false"})])

    raised = None
    try:
        coordinator.establish_connectivity(None)
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    return


def test_the_scheme_is_read_from_the_service_configuration() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"scheme": "https"})])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client = extensions["power: outlet=1 server='pdu-1'"].client
    verification.assert_true(client._host_url.startswith("https://pdu-1:443"))
    return


def test_a_configured_port_is_used_with_the_configured_scheme() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"scheme": "https", "port": 8443})])

    extensions = _extensions_by_key(coordinator.get_control_extensions())

    client = extensions["power: outlet=1 server='pdu-1'"].client
    verification.assert_true(client._host_url.startswith("https://pdu-1:8443"))
    return


def test_an_unknown_scheme_is_a_configuration_error() -> None:
    coordinator = _build_coordinator([_PowerSwitchService("pdu-1", service_config={"scheme": "gopher"})])

    raised = None
    try:
        coordinator.get_control_extensions()
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("gopher" in str(raised))
    return

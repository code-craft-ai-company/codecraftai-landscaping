"""
    Regression tests for how the landscape layers read the declarations of a
    landscape and hand them to the coordinator couplings.

    The layers are built with ``object.__new__`` and only the attributes that
    the methods under test touch are seeded, the same as the other layer tests.

      * the configuration layer does not call the environment hook of the
        couplings;
      * the ``power``, ``serial`` and ``environment`` sections of the ``apod``
        are not device sections;
      * ``validate_landscape`` reads the ``environment`` section from the
        ``apod``, and rejects an ``apod.power`` section with an error that says
        where to declare a power switch;
      * the landscape-wide SSH host key defaults are read from the
        ``apod.environment`` section;
      * the filtered queries of all three layers keep the declaration order;
      * the declarations that no registered coupling integrates are reported
        with a warning, or fail the integration when the activation parameters
        set ``require_all_declarations``.
"""

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

from ccai.testbase import verification

from ccai.errors.exceptions import ConfigurationError

import ccai.landscaping.layers.landscapeconfigurationlayer as landscapeconfigurationlayer_module

from ccai.landscaping.landscapeparameters import LandscapeActivationParams
from ccai.landscaping.layers.landscapeconfigurationlayer import LandscapeConfigurationLayer
from ccai.landscaping.layers.landscapeintegrationlayer import LandscapeIntegrationLayer
from ccai.landscaping.layers.landscapeoperationallayer import LandscapeOperationalLayer


class _Named:
    """
        A stand-in for a device, service, cluster or configuration, that only has a name.
    """

    def __init__(self, name: str) -> None:
        """
            Records the name of the stand-in.

            :param name: The name of the stand-in.
        """
        self.name = name
        return


class _IncludeAllBut:
    """
        An include filter that includes everything except the object with the name given.
    """

    def __init__(self, name: str) -> None:
        """
            Records the name that is not included.

            :param name: The name of the object that is left out.
        """
        self._name = name
        return

    def should_include(self, check_object: Any) -> bool:
        """
            Indicates if the object is included.

            :param check_object: The candidate object.

            :returns: ``True`` unless the object has the name that is left out.
        """
        include = check_object.name != self._name
        return include


class _ExcludeByName:
    """
        An exclude filter that excludes the object with the name given.
    """

    def __init__(self, name: str) -> None:
        """
            Records the name that is excluded.

            :param name: The name of the object that is excluded.
        """
        self._name = name
        return

    def should_exclude(self, check_object: Any) -> bool:
        """
            Indicates if the object is excluded.

            :param check_object: The candidate object.

            :returns: ``True`` if the object has the name that is excluded.
        """
        exclude = check_object.name == self._name
        return exclude


def _build_fake_landscape() -> MagicMock:
    """
        Builds a mock landscape whose ``begin_locked_landscape_scope`` returns a context
        manager that enters and exits cleanly.

        :returns: A ``MagicMock`` standing in for a Landscape object.
    """
    fake_lscape = MagicMock()
    fake_scope = MagicMock()
    fake_scope.__enter__ = MagicMock(return_value=fake_scope)
    fake_scope.__exit__ = MagicMock(return_value=False)
    fake_lscape.begin_locked_landscape_scope.return_value = fake_scope
    return fake_lscape


def _build_configuration_layer(landscape_info: Any = None) -> LandscapeConfigurationLayer:
    """
        Builds a minimally-initialised ``LandscapeConfigurationLayer``.

        :param landscape_info: The landscape declaration that the layer holds.

        :returns: A test-ready :class:`LandscapeConfigurationLayer` instance.
    """
    layer = object.__new__(LandscapeConfigurationLayer)

    layer._credential_manager = None
    layer._landscape_files = None
    layer._landscape_info = landscape_info
    layer._topology_files = None
    layer._topology_info = None

    fake_lscape = _build_fake_landscape()
    layer._lscape_ref = lambda: fake_lscape

    return layer


def _build_integration_layer() -> LandscapeIntegrationLayer:
    """
        Builds a minimally-initialised ``LandscapeIntegrationLayer`` that has no registered
        coordinator couplings and a mock logger.

        :returns: A test-ready :class:`LandscapeIntegrationLayer` instance.
    """
    layer = object.__new__(LandscapeIntegrationLayer)

    layer._integrated_devices = {}
    layer._integrated_services = {}
    layer._integrated_power = {}
    layer._integrated_serial = {}

    layer._integrated_device_groups = {}
    layer._coordinators_for_devices = {}
    layer._coordinators_for_power = {}
    layer._coordinators_for_serial = {}
    layer._coordinators_for_services = {}
    layer._requested_integration_couplings = {}
    layer._serial_request_count = 0

    # Shadow the class logger so the warnings of the layer can be inspected
    layer.logger = MagicMock()

    fake_lscape = _build_fake_landscape()
    layer._lscape_ref = lambda: fake_lscape

    return layer


def _build_operational_layer(clusters: dict) -> LandscapeOperationalLayer:
    """
        Builds a minimally-initialised ``LandscapeOperationalLayer``.

        :param clusters: The table of operational clusters of the layer.

        :returns: A test-ready :class:`LandscapeOperationalLayer` instance.
    """
    layer = object.__new__(LandscapeOperationalLayer)

    layer._operational_clusters = clusters

    fake_lscape = _build_fake_landscape()
    layer._lscape_ref = lambda: fake_lscape

    return layer


# ---------------------------------------------------------------------------
# The configuration layer does not call the environment hook of the couplings
# ---------------------------------------------------------------------------


def test_the_configuration_layer_does_not_call_the_environment_hook() -> None:
    # The test sequencer calls the hook once, after 'attach_to_framework'; the configuration
    # layer has no method that calls it during 'activate_configuration'
    verification.assert_true(not hasattr(LandscapeConfigurationLayer, "attach_to_environment"))
    return


# ---------------------------------------------------------------------------
# locked_get_device_configs() -- the sections that do not declare devices
# ---------------------------------------------------------------------------


def test_power_serial_and_environment_sections_are_not_device_sections() -> None:
    landscape_info = {
        "apod": {
            "environment": {"label": "lab"},
            "clients": [
                {"deviceType": "network/client-linux", "host": "client-1"}
            ],
            "power": [
                {"powerType": "network/power/dli-power", "name": "pdu-1", "host": "pdu-1"}
            ],
            "serial": [
                {"serialType": "network/tcp-serial", "name": "serial-1", "host": "serial-1"}
            ]
        }
    }
    layer = _build_configuration_layer(landscape_info=landscape_info)

    device_configs = layer.locked_get_device_configs()

    verification.assert_equal(len(device_configs), 1)
    verification.assert_equal(device_configs[0]["host"], "client-1")
    verification.assert_equal(device_configs[0]["section"], "clients")

    # Every device configuration has a 'deviceType', which is what the integration layer reads
    for dev_config in device_configs:
        verification.assert_true("deviceType" in dev_config)

    # The serial declarations are still available from their own query
    serial_configs = layer.locked_get_serial_configs()
    verification.assert_equal(len(serial_configs), 1)
    verification.assert_equal(serial_configs[0]["name"], "serial-1")
    return


# ---------------------------------------------------------------------------
# validate_landscape() -- the 'environment' section is a section of the 'apod'
# ---------------------------------------------------------------------------


def test_validate_landscape_reads_the_environment_section_from_the_apod() -> None:
    envinfo = {"label": "lab"}
    landscape_info = {
        "apod": {
            "environment": envinfo
        }
    }
    layer = _build_configuration_layer()

    validated_envinfo = []

    def _fake_validate_landscape_environment(found_envinfo):
        validated_envinfo.append(found_envinfo)
        return [], []

    layer.validate_landscape_environment = _fake_validate_landscape_environment

    errors, warnings = layer.validate_landscape(landscape_info)

    verification.assert_equal(errors, [])
    verification.assert_equal(warnings, [])
    verification.assert_equal(len(validated_envinfo), 1)
    verification.assert_true(validated_envinfo[0] is envinfo)
    return


def test_validate_landscape_rejects_an_apod_power_section() -> None:
    landscape_info = {
        "apod": {
            "power": [
                {"powerType": "network/power/dli-power", "name": "pdu-1", "host": "pdu-1"}
            ]
        }
    }
    layer = _build_configuration_layer()

    errors, warnings = layer.validate_landscape(landscape_info)

    verification.assert_equal(len(errors), 1)
    err_path, err_msg = errors[0]
    verification.assert_equal(err_path, "apod.power")
    verification.assert_true("infrastructure.services" in err_msg)
    verification.assert_true("network/power/dli-power" in err_msg)
    verification.assert_true("features.power" in err_msg)
    return


def test_loading_a_landscape_with_an_apod_power_section_raises_a_configuration_error() -> None:
    landscape_info = {
        "apod": {
            "clients": [
                {"deviceType": "network/client-linux", "host": "client-1"}
            ],
            "power": [
                {"powerType": "network/power/dli-power", "name": "pdu-1", "host": "pdu-1"}
            ]
        }
    }
    layer = _build_configuration_layer()

    original_maps = landscapeconfigurationlayer_module.CONFIGURATION_MAPS
    landscapeconfigurationlayer_module.CONFIGURATION_MAPS = SimpleNamespace(LANDSCAPE_CONFIGURATION_MAP=landscape_info)

    raised = None
    try:
        layer.load_landscape(LandscapeActivationParams())
    except ConfigurationError as xcpt:
        raised = xcpt
    finally:
        landscapeconfigurationlayer_module.CONFIGURATION_MAPS = original_maps

    verification.assert_true(raised is not None)
    verification.assert_true("apod.power" in str(raised))
    verification.assert_true("infrastructure.services" in str(raised))
    return


# ---------------------------------------------------------------------------
# get_host_key_defaults() -- the landscape-wide SSH host key defaults
# ---------------------------------------------------------------------------


def test_host_key_defaults_are_read_from_the_apod_environment_section() -> None:
    landscape_info = {
        "apod": {
            "environment": {"label": "lab", "verify_host_keys": False, "known_hosts_path": "/lab/known_hosts"}
        }
    }
    layer = _build_configuration_layer(landscape_info=landscape_info)

    host_key_defaults = layer.get_host_key_defaults()

    verification.assert_equal(host_key_defaults, {"verify_host_keys": False, "known_hosts_path": "/lab/known_hosts"})
    return


def test_host_key_defaults_are_empty_when_the_landscape_declares_none() -> None:
    no_landscape = _build_configuration_layer(landscape_info=None)
    no_environment = _build_configuration_layer(landscape_info={"apod": {"clients": []}})
    other_settings = _build_configuration_layer(landscape_info={"apod": {"environment": {"label": "lab"}}})

    verification.assert_equal(no_landscape.get_host_key_defaults(), {})
    verification.assert_equal(no_environment.get_host_key_defaults(), {})
    verification.assert_equal(other_settings.get_host_key_defaults(), {})
    return


# ---------------------------------------------------------------------------
# The filtered queries keep the declaration order
# ---------------------------------------------------------------------------


def test_get_device_configs_keeps_the_order_with_only_an_include_filter() -> None:
    configs = [_Named("A"), _Named("B"), _Named("C"), _Named("D")]
    layer = _build_configuration_layer()
    layer.locked_get_device_configs = lambda: list(configs)

    result = layer.get_device_configs(include_filters=[_IncludeAllBut("B")])

    verification.assert_equal([cfg.name for cfg in result], ["A", "C", "D"])
    return


def test_get_device_configs_keeps_the_order_with_only_an_exclude_filter() -> None:
    configs = [_Named("A"), _Named("B"), _Named("C"), _Named("D")]
    layer = _build_configuration_layer()
    layer.locked_get_device_configs = lambda: list(configs)

    result = layer.get_device_configs(exclude_filters=[_ExcludeByName("B")])

    verification.assert_equal([cfg.name for cfg in result], ["A", "C", "D"])
    return


def test_get_devices_keeps_the_order_with_only_one_filter_list() -> None:
    layer = _build_integration_layer()
    for name in ["A", "B", "C", "D"]:
        layer._integrated_devices[name] = _Named(name)

    included = layer.get_devices(include_filters=[_IncludeAllBut("C")])
    excluded = layer.get_devices(exclude_filters=[_ExcludeByName("C")])
    unfiltered = layer.get_devices()

    verification.assert_equal([dev.name for dev in included], ["A", "B", "D"])
    verification.assert_equal([dev.name for dev in excluded], ["A", "B", "D"])
    verification.assert_equal([dev.name for dev in unfiltered], ["A", "B", "C", "D"])
    return


def test_get_services_keeps_the_order_with_only_one_filter_list() -> None:
    layer = _build_integration_layer()
    for name in ["A", "B", "C", "D"]:
        layer._integrated_services[name] = _Named(name)

    included = layer.get_services(include_filters=[_IncludeAllBut("A")])
    excluded = layer.get_services(exclude_filters=[_ExcludeByName("A")])

    verification.assert_equal([svc.name for svc in included], ["B", "C", "D"])
    verification.assert_equal([svc.name for svc in excluded], ["B", "C", "D"])
    return


def test_get_clusters_keeps_the_order_with_only_one_filter_list() -> None:
    clusters = {}
    for name in ["A", "B", "C", "D"]:
        clusters[name] = _Named(name)
    layer = _build_operational_layer(clusters)

    included = layer.get_clusters(include_filters=[_IncludeAllBut("D")])
    excluded = layer.get_clusters(exclude_filters=[_ExcludeByName("D")])

    verification.assert_equal([clu.name for clu in included], ["A", "B", "C"])
    verification.assert_equal([clu.name for clu in excluded], ["A", "B", "C"])
    return


# ---------------------------------------------------------------------------
# The declarations that no registered coupling integrates are reported
# ---------------------------------------------------------------------------


def test_devices_without_a_registered_coupling_are_reported_with_a_warning() -> None:
    layer = _build_integration_layer()

    layer_config = MagicMock()
    layer_config.get_device_configs.return_value = [
        {"deviceType": "network/unheard-of", "section": "clients", "host": "client-9", "name": "nine"}
    ]

    devices = layer._initialize_landscape_devices(layer_config)

    verification.assert_equal(devices, {})
    verification.assert_equal(layer.logger.warning.call_count, 1)

    wrnmsg = layer.logger.warning.call_args[0][0]
    verification.assert_true("network/unheard-of" in wrnmsg)
    verification.assert_true("client-9" in wrnmsg)
    return


def test_services_without_a_registered_coupling_are_reported_with_a_warning() -> None:
    layer = _build_integration_layer()

    layer_config = MagicMock()
    layer_config.get_service_configs.return_value = [
        {"serviceType": "service/unheard-of", "host": "svc-9", "name": "nine"}
    ]

    services = layer._initialize_landscape_services(layer_config)

    verification.assert_equal(services, {})
    verification.assert_equal(layer.logger.warning.call_count, 1)

    wrnmsg = layer.logger.warning.call_args[0][0]
    verification.assert_true("service/unheard-of" in wrnmsg)
    verification.assert_true("svc-9" in wrnmsg)
    return


def test_the_integration_layer_has_no_apod_power_path() -> None:
    # Power switches are services, the configuration layer has no query for 'apod.power'
    # and the integration layer does not integrate it
    verification.assert_true(not hasattr(LandscapeConfigurationLayer, "get_power_configs"))
    verification.assert_true(not hasattr(LandscapeConfigurationLayer, "locked_get_power_configs"))
    verification.assert_true(not hasattr(LandscapeIntegrationLayer, "_initialize_landscape_power"))
    return


def test_require_all_declarations_fails_on_devices_without_a_registered_coupling() -> None:
    layer = _build_integration_layer()

    layer_config = MagicMock()
    layer_config.get_device_configs.return_value = [
        {"deviceType": "network/unheard-of", "section": "clients", "host": "client-9", "name": "nine"},
        {"deviceType": "network/also-unheard-of", "section": "clients", "host": "client-10", "name": "ten"}
    ]

    raised = None
    try:
        layer._initialize_landscape_devices(layer_config, LandscapeActivationParams(require_all_declarations=True))
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    errmsg = str(raised)
    verification.assert_true("network/unheard-of" in errmsg)
    verification.assert_true("client-9" in errmsg)
    verification.assert_true("network/also-unheard-of" in errmsg)
    verification.assert_true("client-10" in errmsg)
    verification.assert_equal(layer.logger.warning.call_count, 0)
    return


def test_require_all_declarations_fails_on_services_without_a_registered_coupling() -> None:
    layer = _build_integration_layer()

    layer_config = MagicMock()
    layer_config.get_service_configs.return_value = [
        {"serviceType": "service/unheard-of", "host": "svc-9", "name": "nine"}
    ]

    raised = None
    try:
        layer._initialize_landscape_services(layer_config, LandscapeActivationParams(require_all_declarations=True))
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("service/unheard-of" in str(raised))
    verification.assert_true("svc-9" in str(raised))
    return


def test_require_all_declarations_is_off_by_default() -> None:
    verification.assert_equal(LandscapeActivationParams().require_all_declarations, False)

    layer = _build_integration_layer()

    layer_config = MagicMock()
    layer_config.get_device_configs.return_value = [
        {"deviceType": "network/unheard-of", "section": "clients", "host": "client-9", "name": "nine"}
    ]

    devices = layer._initialize_landscape_devices(layer_config, LandscapeActivationParams())

    verification.assert_equal(devices, {})
    verification.assert_equal(layer.logger.warning.call_count, 1)
    return


def test_nothing_is_reported_when_every_declaration_has_a_coupling() -> None:
    layer = _build_integration_layer()

    layer_config = MagicMock()
    layer_config.get_device_configs.return_value = []
    layer_config.get_service_configs.return_value = []

    layer._initialize_landscape_devices(layer_config)
    layer._initialize_landscape_services(layer_config)

    verification.assert_equal(layer.logger.warning.call_count, 0)
    return

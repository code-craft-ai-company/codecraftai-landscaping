"""
    Regression tests for :meth:`LandscapeIntegrationLayer.register_discovered_device` (D41), the
    public call that a coordinator uses to add a device that it discovered at run time, a device
    that the landscape configuration does not declare.

    The layers are the real layer classes, wired to a small stand-in landscape that has a real
    landscape lock, so the registration, the operational pool and the filters are exercised as they
    run in a landscape.
"""

from typing import Any, Dict, List, Optional

import threading
import weakref

from ccai.testbase import verification

from ccai.errors.exceptions import CheckoutError, ConfigurationError, SemanticError

from ccai.xmodules.xthreading.lockscopes import LockedScope

from ccai.landscaping.excludefilters import ExcludeDeviceByName
from ccai.landscaping.friendlyidentifier import FriendlyIdentifier
from ccai.landscaping.includefilters import IncludeDeviceByName
from ccai.landscaping.landscapedevice import LandscapeDevice
from ccai.landscaping.landscapeparameters import LandscapeActivationParams
from ccai.landscaping.layers.landscapeintegrationlayer import LandscapeIntegrationLayer
from ccai.landscaping.layers.landscapeoperationallayer import LandscapeOperationalLayer


class _StandInConfigurationLayer:
    """
        Configuration layer stand-in for a landscape file that declares no device and no service.
    """

    landscape_info = {}

    def get_device_configs(self) -> List[dict]:
        """
            :returns: No device declarations.
        """
        return []

    def get_service_configs(self) -> List[dict]:
        """
            :returns: No service declarations.
        """
        return []


class _StandInLandscape:
    """
        Landscape stand-in with a real landscape lock and the real integration and operational layers.
    """

    def __init__(self) -> None:
        """
            Creates the stand-in landscape and its layers.
        """
        self.landscape_lock = threading.RLock()
        self.layer_configuration = _StandInConfigurationLayer()
        self.layer_integration = LandscapeIntegrationLayer(self)
        self.layer_operational = LandscapeOperationalLayer(self)
        return

    def begin_locked_landscape_scope(self) -> LockedScope:
        """
            :returns: A locked scope on the landscape lock.
        """
        lkd_scope = LockedScope(self.landscape_lock)
        return lkd_scope


class _StandInCoordinator:
    """
        Coordinator stand-in that discovers devices.
    """

    def __init__(self, lscape: Any) -> None:
        """
            :param lscape: The landscape the coordinator was created for.
        """
        self.lscape = lscape
        return

    def establish_connectivity(self, activation_params: LandscapeActivationParams) -> List[tuple]:
        """
            :returns: No connectivity results.
        """
        return []


class _StandInDiscoveryCoupling:
    """
        Device coupling stand-in whose coordinator discovers unknown devices.
    """

    discovers_unknown_devices = True

    created: List[_StandInCoordinator] = []

    @classmethod
    def create_coordinator(cls, landscape: Any) -> _StandInCoordinator:
        """
            :param landscape: The landscape to create the coordinator for.

            :returns: A new coordinator.
        """
        coord = _StandInCoordinator(landscape)
        cls.created.append(coord)
        return coord


def _build_device(coord: _StandInCoordinator, identity: str, name: Optional[str] = None, group: str = "") -> tuple:
    """
        Builds a minimally-initialised discovered device.

        :param coord: The coordinator that discovered the device.
        :param identity: The identity (friendly identifier hint) of the device.
        :param name: The device name, defaults to the identity.
        :param group: The device group.

        :returns: The ``(friendly_id, device)`` pair.
    """
    if name is None:
        name = identity

    friendly_id = FriendlyIdentifier("uuid:{}".format(identity), identity)

    device = object.__new__(LandscapeDevice)
    device._coord_ref = weakref.ref(coord)
    device._friendly_id = friendly_id
    device._device_type = "network/upnp"
    device._role = None
    device._group = group
    device._name = name
    device._configured_ipaddr = None

    return friendly_id, device


def _build_landscape(allow_unknown_devices: bool = True, operational: bool = True) -> _StandInLandscape:
    """
        Builds an integrated stand-in landscape.

        :param allow_unknown_devices: The 'allow_unknown_devices' activation parameter.
        :param operational: When ``True``, the operational pools are initialized as well.

        :returns: The stand-in landscape.
    """
    lscape = _StandInLandscape()

    activation_params = LandscapeActivationParams(allow_unknown_devices=allow_unknown_devices)
    lscape.layer_integration.initialize_landscape(activation_params)

    if operational:
        lscape.layer_operational._initialize_operational_pools()

    return lscape


def test_register_discovered_device_adds_to_devices_filters_and_checkout() -> None:
    lscape = _build_landscape()
    coord = _StandInCoordinator(lscape)

    friendly_id, device = _build_device(coord, "dev-a", name="Living Room TV")
    lscape.layer_integration.register_discovered_device(coord, friendly_id, device)

    devices = lscape.layer_integration.get_devices()
    verification.assert_equal(devices, [device])

    included = lscape.layer_integration.get_devices(include_filters=[IncludeDeviceByName("Living Room TV")])
    verification.assert_equal(included, [device])

    excluded = lscape.layer_integration.get_devices(exclude_filters=[ExcludeDeviceByName("Living Room TV")])
    verification.assert_equal(excluded, [])

    layer_op = lscape.layer_operational
    verification.assert_equal(layer_op.available_devices, {"dev-a": device})

    layer_op.checkout_device(device)
    verification.assert_equal(layer_op.available_devices, {})

    layer_op.checkin_device(device)
    verification.assert_equal(layer_op.available_devices, {"dev-a": device})
    return


def test_register_discovered_device_before_operational_pools_is_in_the_pool_later() -> None:
    lscape = _build_landscape(operational=False)
    coord = _StandInCoordinator(lscape)

    friendly_id, device = _build_device(coord, "dev-early")
    lscape.layer_integration.register_discovered_device(coord, friendly_id, device)

    verification.assert_equal(lscape.layer_operational.available_devices, {})

    lscape.layer_operational._initialize_operational_pools()
    verification.assert_equal(lscape.layer_operational.available_devices, {"dev-early": device})
    return


def test_register_discovered_device_without_allow_unknown_devices_raises_semanticerror() -> None:
    lscape = _build_landscape(allow_unknown_devices=False)
    coord = _StandInCoordinator(lscape)

    friendly_id, device = _build_device(coord, "dev-b")

    raised_error = None
    try:
        lscape.layer_integration.register_discovered_device(coord, friendly_id, device)
    except SemanticError as err:
        raised_error = err

    verification.assert_equal(raised_error is not None, True)
    verification.assert_equal("allow_unknown_devices" in str(raised_error), True)
    verification.assert_equal(lscape.layer_integration.get_devices(), [])
    verification.assert_equal(lscape.layer_operational.available_devices, {})
    return


def test_register_discovered_device_same_object_twice_is_idempotent() -> None:
    lscape = _build_landscape()
    coord = _StandInCoordinator(lscape)

    friendly_id, device = _build_device(coord, "dev-c", group="tvs")
    lscape.layer_integration.register_discovered_device(coord, friendly_id, device)
    lscape.layer_integration.register_discovered_device(coord, friendly_id, device)

    verification.assert_equal(lscape.layer_integration.get_devices(), [device])
    verification.assert_equal(lscape.layer_operational.available_devices, {"dev-c": device})
    verification.assert_equal(lscape.layer_integration.integrated_device_groups["tvs"].items, [device])

    # A device that is checked out is not put back in the pool by a repeated registration
    lscape.layer_operational.checkout_device(device)
    lscape.layer_integration.register_discovered_device(coord, friendly_id, device)
    verification.assert_equal(lscape.layer_operational.available_devices, {})

    raised_error = None
    try:
        lscape.layer_operational.checkout_device(device)
    except CheckoutError as err:
        raised_error = err
    verification.assert_equal(raised_error is not None, True)
    return


def test_register_discovered_device_duplicate_identity_raises_configurationerror() -> None:
    lscape = _build_landscape()
    coord = _StandInCoordinator(lscape)

    friendly_id, device = _build_device(coord, "dev-d")
    lscape.layer_integration.register_discovered_device(coord, friendly_id, device)

    other_friendly_id, other_device = _build_device(coord, "dev-d", name="impostor")

    raised_error = None
    try:
        lscape.layer_integration.register_discovered_device(coord, other_friendly_id, other_device)
    except ConfigurationError as err:
        raised_error = err

    verification.assert_equal(raised_error is not None, True)
    verification.assert_equal("dev-d" in str(raised_error), True)
    verification.assert_equal(lscape.layer_integration.get_devices(), [device])
    verification.assert_equal(lscape.layer_operational.available_devices, {"dev-d": device})
    return


def test_register_discovered_device_from_many_threads_registers_each_device_once() -> None:
    lscape = _build_landscape()
    coord = _StandInCoordinator(lscape)

    pairs = [_build_device(coord, "dev-{}".format(index)) for index in range(40)]

    errors: List[BaseException] = []

    def _register_all():
        for friendly_id, device in pairs:
            try:
                lscape.layer_integration.register_discovered_device(coord, friendly_id, device)
            except BaseException as xcpt: # pylint: disable=broad-except
                errors.append(xcpt)
        return

    workers = [threading.Thread(target=_register_all, daemon=True) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(30)

    expected: Dict[str, LandscapeDevice] = {friendly_id.identity: device for friendly_id, device in pairs}

    verification.assert_equal(errors, [])
    verification.assert_equal(len(lscape.layer_integration.get_devices()), len(pairs))
    verification.assert_equal(lscape.layer_operational.available_devices, expected)
    return


def test_discovery_coupling_gets_a_coordinator_without_declarations_when_unknown_devices_allowed() -> None:
    integ_key = "apod:devices:deviceType:network/upnp"

    _StandInDiscoveryCoupling.created = []
    lscape = _StandInLandscape()
    lscape.layer_integration._requested_integration_couplings[integ_key] = _StandInDiscoveryCoupling
    lscape.layer_integration.initialize_landscape(LandscapeActivationParams(allow_unknown_devices=True))

    coordinators = lscape.layer_integration.coordinators_for_devices
    verification.assert_equal(list(coordinators.keys()), [integ_key])
    verification.assert_equal(coordinators[integ_key] is _StandInDiscoveryCoupling.created[0], True)

    # Without 'allow_unknown_devices' there is no discovery mode, nothing is declared, no coordinator
    _StandInDiscoveryCoupling.created = []
    lscape = _StandInLandscape()
    lscape.layer_integration._requested_integration_couplings[integ_key] = _StandInDiscoveryCoupling
    lscape.layer_integration.initialize_landscape(LandscapeActivationParams())

    verification.assert_equal(lscape.layer_integration.coordinators_for_devices, {})
    verification.assert_equal(_StandInDiscoveryCoupling.created, [])
    return

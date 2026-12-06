"""
    .. module:: landscapeintegrationlayer
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the :class:`LandscapeItegrationLayer` class which is used
    to load initialize the test landscape and integrate with all the available
    landscape resources.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>

"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []



from typing import Any, Dict, List, Optional, TYPE_CHECKING

import os

from ccai.errors.exceptions import ConfigurationError, SemanticError

from ccai.interfaces.iexcludefilter import IExcludeFilter
from ccai.interfaces.iincludefilter import IIncludeFilter

from ccai.testbase.coupling.integrationcoupling import IntegrationCouplingType

from ccai.landscaping.constants import DeviceExtensionType
from ccai.landscaping.coordinatorbase import CoordinatorBase
from ccai.landscaping.coupling.coordinatorcoupling import CoordinatorCoupling
from ccai.landscaping.layers.landscapinglayerbase import LandscapingLayerBase
from ccai.landscaping.layers.landscapeconfigurationlayer import LandscapeConfigurationLayer
from ccai.landscaping.friendlyidentifier import FriendlyIdentifier
from ccai.landscaping.landscapedevice import LandscapeDevice
from ccai.landscaping.landscapedevicegroup import LandscapeDeviceGroup
from ccai.landscaping.landscapeservice import LandscapeService

from ccai.landscaping.landscapeparameters import (
    DEFAULT_LANDSCAPE_ACTIVATION_PARAMS,
    LandscapeActivationParams
)

if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape


class LandscapeIntegrationLayer(LandscapingLayerBase):
    """
        Layer responsible for integrating instances of declared and discovered devices, services and controls.
    """

    def __init__(self, lscape: "Landscape"):
        """
            Creates a :class:`LandscapeIntegrationLayer` instance.

            :param lscape: The owning :class:`Landscape` object.
        """
        super().__init__(lscape)
        # NB: initialise to empty dicts (not None) so the @property accessors
        # below — which call ``.copy()`` unconditionally — never AttributeError
        # when a config-init path runs but a per-category init path (e.g.
        # `_initialize_landscape_serial`) is skipped because device activation
        # is disabled or the relevant coordinators were never registered.
        #
        # The power tables stay empty: power switches are services (declared under
        # 'infrastructure.services'), they are in the service tables.  The tables and
        # their accessors are kept so that callers of the accessors keep working.
        self._integrated_devices: Dict[str, LandscapeDevice] = {}
        self._integrated_power: Dict[str, Any] = {}
        self._integrated_serial: Dict[str, Any] = {}
        self._integrated_services: Dict[str, LandscapeService] = {}

        self._devices_by_ext_type: Dict[str, Dict[str, LandscapeDevice]] = {}

        self._integrated_device_groups: Dict[str, LandscapeDeviceGroup] = {}

        self._requested_integration_couplings: Dict[str, IntegrationCouplingType] = {}

        self._coordinators_for_devices = {}
        self._coordinators_for_power = {}
        self._coordinators_for_serial = {}
        self._coordinators_for_services = {}

        self._serial_request_count = 0

        # Set from the activation parameters by 'initialize_landscape', a coordinator can only register
        # the devices that it discovers when the activation allows unknown devices
        self._allow_unknown_devices = False
        return
    
    @property
    def coordinators_for_devices(self) -> Dict[str, CoordinatorBase]:
        """
            Provides a thread safe copy of the device coordinator table.
        """
        coord_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            coord_table = self._coordinators_for_devices.copy()

        return coord_table
    
    @property
    def coordinators_for_power(self) -> Dict[str, CoordinatorBase]:
        """
            Provides a thread safe copy of the power coordinator table.  The table is empty, power
            switches are services and their coordinators are in :attr:`coordinators_for_services`.
        """
        coord_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            coord_table = self._coordinators_for_power.copy()

        return coord_table
    
    @property
    def coordinators_for_serial(self) -> Dict[str, CoordinatorBase]:
        """
            Provides a thread safe copy of the serial coordinator table.
        """
        coord_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            coord_table = self._coordinators_for_serial.copy()

        return coord_table

    @property
    def coordinators_for_services(self) -> Dict[str, CoordinatorBase]:
        """
            Provides a thread safe copy of the service coordinator table.
        """
        coord_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            coord_table = self._coordinators_for_services.copy()

        return coord_table

    @property
    def integrated_device_groups(self) -> Dict[str, LandscapeDeviceGroup]:
        """
            Provides a thread safe copy of the integration device group dictionary.
        """
        idevicegroups = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            idevicegroups = self._integrated_device_groups.copy()

        return idevicegroups

    @property
    def integrated_devices(self) -> Dict[str, LandscapeDevice]:
        """
            Provides a thread safe copy of the integration device dictionary.
        """
        idevices = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            idevices = self._integrated_devices.copy()

        return idevices
    
    @property
    def integrated_power(self) -> Dict[str, Any]:
        """
            Provides a thread safe copy of the integration power dictionary.  The dictionary is empty,
            power switches are services and are in :attr:`integrated_services`.
        """
        ipower = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            ipower = self._integrated_power.copy()

        return ipower
    
    @property
    def integrated_serial(self) -> Dict[str, Any]:
        """
            Provides a thread safe copy of the integration serial dictionary.
        """
        iserial = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            iserial = self._integrated_serial.copy()

        return iserial

    @property
    def integrated_services(self) -> Dict[str, LandscapeService]:
        """
            Provides a thread safe copy of the integration services dictionary.
        """
        iservices = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            iservices = self._integrated_services.copy()

        return iservices

    @property
    def requested_integration_couplings(self) -> Dict[str, IntegrationCouplingType]:
        """
            Returns a table of the installed integration couplings found.
        """
        return self._requested_integration_couplings

    def get_devices(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None) -> List[LandscapeDevice]:
        """
            Gets a copy of the integrated devices list.

            :param include_filters: Optional list of include filters; a device is kept if ANY
                                    filter says to include it (OR semantics, matching the
                                    convention used elsewhere in the layer).
            :param exclude_filters: Optional list of exclude filters; a device is dropped if
                                    ANY filter says to exclude it (i.e. a device is kept only
                                    when NO filter says to exclude it).
        """
        lscape = self.landscape

        candidate_devices = None

        with lscape.begin_locked_landscape_scope() as locked:
            candidate_devices = [dev for dev in self._integrated_devices.values()]

        selected_devices = []

        # The candidates are walked in order so that the result keeps the declaration
        # order, whichever combination of filters is passed.
        if include_filters is None:
            selected_devices = candidate_devices
        else:
            for dev in candidate_devices:
                for ifilter in include_filters:
                    if ifilter.should_include(dev):
                        selected_devices.append(dev)
                        break

        if exclude_filters is not None:
            candidate_devices = selected_devices

            selected_devices = []

            for dev in candidate_devices:
                is_excluded = False
                for xfilter in exclude_filters:
                    if xfilter.should_exclude(dev):
                        is_excluded = True
                        break
                if not is_excluded:
                    selected_devices.append(dev)

        return selected_devices

    def get_services(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None) -> List[LandscapeService]:
        """
            Gets a copy of the integrated service list.

            :param include_filters: Optional list of include filters; a service is kept if ANY
                                    filter says to include it.
            :param exclude_filters: Optional list of exclude filters; a service is dropped if
                                    ANY filter says to exclude it (i.e. a service is kept only
                                    when NO filter says to exclude it).
        """
        lscape = self.landscape

        candidate_services = None

        with lscape.begin_locked_landscape_scope() as locked:
            candidate_services = [svc for svc in self._integrated_services.values()]

        selected_services = []

        # The candidates are walked in order so that the result keeps the declaration
        # order, whichever combination of filters is passed.
        if include_filters is None:
            selected_services = candidate_services
        else:
            for svc in candidate_services:
                for ifilter in include_filters:
                    if ifilter.should_include(svc):
                        selected_services.append(svc)
                        break

        if exclude_filters is not None:
            candidate_services = selected_services

            selected_services = []

            for svc in candidate_services:
                is_excluded = False
                for xfilter in exclude_filters:
                    if xfilter.should_exclude(svc):
                        is_excluded = True
                        break
                if not is_excluded:
                    selected_services.append(svc)

        return selected_services

    def initialize_landscape(self, activation_params: LandscapeActivationParams):
        """
            Initializes landscape devices and services for integration.

            :param activation_params: Activation parameters controlling initialization.
        """
        lscape = self.landscape

        devices = None
        with lscape.begin_locked_landscape_scope() as locked:

            self._allow_unknown_devices = activation_params.allow_unknown_devices

            layer_config = lscape.layer_configuration

            if layer_config.landscape_info is not None:

                if not activation_params.disable_device_activation:
                    # Initialize the devices so we know what they are, this will create a LandscapeDevice object for each device
                    # and register it in the all_devices table where it can be found by the device coordinators for further activation
                    devices = self._initialize_landscape_devices(layer_config, activation_params)

                    # A device that is configured for power is attached to its power switch by the
                    # operational layer, from the control extensions of the power switch services.
                    if self._serial_request_count > 0:
                        self._initialize_landscape_serial(layer_config, activation_params)
                else:
                    self.logger.info("LandscapeIntegrationLayer: 'Device Activation' was disabled.")
                    devices = {}

                if not activation_params.disable_service_activation:
                    services = self._initialize_landscape_services(layer_config, activation_params)
                else:
                    self.logger.info("LandscapeIntegrationLayer: 'Service Activation' was disabled.")
                    services = {}

                self._integrated_devices = devices.copy()
                self._integrated_services = services.copy()
            else:
                self._integrated_devices = {}
                self._integrated_power = {}
                self._integrated_serial = {}
                self._integrated_services = {}

        self._initialize_landscape_device_groups()

        return

    def register_device_extension_association(self, ext_type: DeviceExtensionType, device: LandscapeDevice):
        """
            This method is called by coordinator device in order to register device type
            associations for the device that a coordinator is creating.  A coornidator may
            create devices that have the characteristics of mulitiple devices.  For example,
            a cluster node device might have multiple device extension associations:

            :param ext_type: The device extension type to associate with the device being registered.
            :param device: The device being registered.
        """

        ext_for_type_table = None
        
        if ext_type in self._devices_by_ext_type:
            ext_for_type_table = self._devices_by_ext_type[ext_type]
        else:
            ext_for_type_table = {}
            self._devices_by_ext_type[ext_type] = ext_for_type_table
        
        ext_for_type_table[device.identity] = device

        return

    def register_discovered_device(self, coordinator: CoordinatorBase, friendly_id: FriendlyIdentifier, device: LandscapeDevice):
        """
            Called by a coordinator to add a device that it discovered at run time, a device that the
            landscape configuration does not declare.  The device is added to the integrated devices
            (and to the device group of its ``group``, if it has one), so :meth:`get_devices` and the
            filters see it, and, once the operational layer has initialized its pools, to the operational
            device pool, so it is in ``available_devices`` and can be checked out.

            The call is thread safe, it holds the landscape lock.  It is honoured only when the
            activation parameters set ``allow_unknown_devices``.  Registering the same device object
            again does nothing.  Coordinators call it once the landscape is integrated, from their
            ``activate`` or ``establish_connectivity`` or later (for example, from a presence
            notification), not from ``create_landscape_device``.

            :param coordinator: The coordinator that discovered the device and that manages it.
            :param friendly_id: The friendly identifier of the device; the device is registered under
                                its ``identity``.
            :param device: The discovered device.

            :raises SemanticError: When the activation parameters do not set ``allow_unknown_devices``.
            :raises ConfigurationError: When a different device is already integrated under the same
                                        identity.
        """
        lscape = self.landscape

        with lscape.begin_locked_landscape_scope() as locked:

            identity = friendly_id.identity
            coord_desc = type(coordinator).__name__

            if not self._allow_unknown_devices:
                errmsg = "The coordinator '{}' cannot register the discovered device '{}', registering " \
                    "discovered devices needs 'allow_unknown_devices' in the activation parameters.".format(
                        coord_desc, identity)
                raise SemanticError(errmsg)

            if identity in self._integrated_devices:
                existing = self._integrated_devices[identity]
                if existing is device:
                    return

                errmsg_lines = [
                    "The coordinator '{}' registered a discovered device with the identity '{}', which is already used by another device.".format(
                        coord_desc, identity),
                    "    REGISTERED: {}".format(repr(device)),
                    "    EXISTING: {}".format(repr(existing))
                ]
                errmsg = os.linesep.join(errmsg_lines)
                raise ConfigurationError(errmsg)

            self._integrated_devices[identity] = device

            group_name = device.group
            if group_name != "":
                if group_name in self._integrated_device_groups:
                    self._integrated_device_groups[group_name].items.append(device)
                else:
                    self._integrated_device_groups[group_name] = LandscapeDeviceGroup(group_name, [device])

            lscape.layer_operational.checkin_discovered_device(identity, device)

            self.logger.info("LandscapeIntegrationLayer: The coordinator '{}' registered the discovered device '{}'.".format(
                coord_desc, identity))

        return

    def register_integration_dependency(self, coupling: IntegrationCouplingType):
        """
            This method should be called from the attach_to_environment methods from individual couplings
            in order to register the base level integrations.  Integrations can be hierarchical so it
            is only necessary to register the root level integration couplings, the descendant couplings can
            be called from the root level couplings.

            :param role: The name of a role to assign for a coupling.
            :param coupling: The coupling to register for the associated role.
        """

        lscape = self.landscape

        with lscape.begin_locked_landscape_scope() as locked:
            integ_key = coupling.get_integration_key()
            self._requested_integration_couplings[integ_key] = coupling

        return

    def topology_overlay(self) -> None:
        """
            Performs any topology overlay operations required after integration.

            :returns: ``None``
        """
        return
    

    def _initialize_landscape_device_groups(self):
        """
            Creates groups for devices that share a common group name.

            :returns: ``None``
        """
        dev_group_table = {}

        for dev_obj in self._integrated_devices.values():
            group_name = dev_obj.group
            if group_name != "":
                device_list = None
                if group_name in dev_group_table:
                    device_list = dev_group_table[group_name]
                else:
                    device_list = []
                    dev_group_table[group_name] = device_list
                device_list.append(dev_obj)
        
        for group_name, group_items in dev_group_table.items():
            device_group = LandscapeDeviceGroup(group_name, group_items)
            self._integrated_device_groups[group_name] = device_group

        return 
    

    def _initialize_landscape_devices(self, layer_config: LandscapeConfigurationLayer,
                                      activation_params: LandscapeActivationParams = DEFAULT_LANDSCAPE_ACTIVATION_PARAMS) -> Dict[FriendlyIdentifier, LandscapeDevice]:
        """
            Creates landscape device objects from configuration.

            :param layer_config: The configuration layer containing device info.
            :param activation_params: Activation parameters, 'require_all_declarations' decides if a
                                      declaration without a registered coupling is an error, and with
                                      'allow_unknown_devices' a coupling that sets 'discovers_unknown_devices'
                                      gets its coordinator even when no device of its type is declared.

            :returns: Mapping of device identity to landscape device instance.
            :rtype: Dict[FriendlyIdentifier, LandscapeDevice]
        """
        unrecognized_device_configs = []

        devices: Dict[FriendlyIdentifier: LandscapeDevice] = {}

        requested_coupling_table = self._requested_integration_couplings

        device_configs = layer_config.get_device_configs()

        if len(device_configs) > 0:
            lscape = self.landscape

            for dev_config_info in device_configs:
                dev_type = dev_config_info["deviceType"]
                dev_section = dev_config_info["section"]
                dev_integ_key = f"apod:{dev_section}:deviceType:{dev_type}"

                if dev_integ_key in requested_coupling_table:
                    coord_coupling: CoordinatorCoupling = requested_coupling_table[dev_integ_key]

                    # If we don't have a device coordinator for this type of device yet,
                    # create one.
                    coordinator = None
                    if dev_integ_key in self._coordinators_for_devices:
                        coordinator = self._coordinators_for_devices[dev_integ_key]
                    else:
                        coordinator = coord_coupling.create_coordinator(lscape)
                        self._coordinators_for_devices[dev_integ_key] = coordinator

                    friendly_id, lsdevice = coordinator.create_landscape_device(lscape, dev_config_info)

                    if lsdevice.is_configured_for_serial:
                        self._serial_request_count += 1

                    devices[friendly_id.identity] = lsdevice
                else:
                    unrecognized_device_configs.append(dev_config_info)

        self._report_unrecognized_configs("devices", "deviceType", unrecognized_device_configs, activation_params)

        # In discovery mode a coupling whose coordinator discovers unknown devices gets its coordinator
        # even when the configuration declares no device of its type, the coordinator then registers
        # the devices that it discovers with 'register_discovered_device'
        if activation_params.allow_unknown_devices:
            lscape = self.landscape

            for dev_integ_key, coord_coupling in requested_coupling_table.items():
                if not getattr(coord_coupling, "discovers_unknown_devices", False):
                    continue

                if not dev_integ_key.startswith("apod:") or ":deviceType:" not in dev_integ_key:
                    continue

                if dev_integ_key not in self._coordinators_for_devices:
                    coordinator = coord_coupling.create_coordinator(lscape)
                    self._coordinators_for_devices[dev_integ_key] = coordinator

        return devices


    def _initialize_landscape_serial(self, layer_config: LandscapeConfigurationLayer,
                                     activation_params: LandscapeActivationParams = DEFAULT_LANDSCAPE_ACTIVATION_PARAMS):
        """
            Initializes serial connectivity interfaces for landscape devices.

            :param layer_config: Configuration layer providing serial information.
            :param activation_params: Activation parameters, 'require_all_declarations' decides if a
                                      declaration without a registered coupling is an error.
        """
        unrecognized_serial_configs = []

        serial_configs = layer_config.get_serial_configs()

        if len(serial_configs) > 0:
            lscape = self.landscape
            requested_coupling_table = self._requested_integration_couplings

            if self._integrated_serial is None:
                self._integrated_serial = {}

            for serial_config_info in serial_configs:
                serial_type = serial_config_info["serialType"]
                serial_integ_key = f"apod:serial:serialType:{serial_type}"

                if serial_integ_key in requested_coupling_table:
                    coord_coupling: CoordinatorCoupling = requested_coupling_table[serial_integ_key]

                    coordinator = None
                    if serial_integ_key in self._coordinators_for_serial:
                        coordinator = self._coordinators_for_serial[serial_integ_key]
                    else:
                        coordinator = coord_coupling.create_coordinator(lscape)
                        self._coordinators_for_serial[serial_integ_key] = coordinator

                    friendly_id, lsdevice = coordinator.create_landscape_device(lscape, serial_config_info)

                    self._integrated_serial[friendly_id.identity] = lsdevice
                else:
                    unrecognized_serial_configs.append(serial_config_info)

        self._report_unrecognized_configs("serial", "serialType", unrecognized_serial_configs, activation_params)

        return

    def _initialize_landscape_services(self, layer_config: LandscapeConfigurationLayer,
                                       activation_params: LandscapeActivationParams = DEFAULT_LANDSCAPE_ACTIVATION_PARAMS) -> Dict[FriendlyIdentifier, LandscapeService]:
        """
            Creates landscape service objects from configuration.

            :param layer_config: Configuration layer providing service information.
            :param activation_params: Activation parameters, 'require_all_declarations' decides if a
                                      declaration without a registered coupling is an error.

            :returns: Mapping of service identity to service instances.
            :rtype: Dict[FriendlyIdentifier, LandscapeService]
        """
        unrecognized_service_configs = []

        services: Dict[FriendlyIdentifier: LandscapeService] = {}

        requested_coupling_table = self._requested_integration_couplings

        service_configs = layer_config.get_service_configs()

        if len(service_configs) > 0:
            lscape = self.landscape

            for svc_config_info in service_configs:
                svc_type = svc_config_info["serviceType"]
                svc_integ_key = f"infrastructure:services:serviceType:{svc_type}"

                if svc_integ_key in requested_coupling_table:
                    coord_coupling: CoordinatorCoupling = requested_coupling_table[svc_integ_key]

                    # If we don't have a device coordinator for this type of device yet,
                    # create one.
                    coordinator = None
                    if svc_integ_key in self._coordinators_for_services:
                        coordinator = self._coordinators_for_services[svc_integ_key]
                    else:
                        coordinator = coord_coupling.create_coordinator(lscape)
                        self._coordinators_for_services[svc_integ_key] = coordinator

                    friendly_id, lssvc = coordinator.create_landscape_service(lscape, svc_config_info)

                    services[friendly_id.identity] = lssvc
                else:
                    unrecognized_service_configs.append(svc_config_info)

        self._report_unrecognized_configs("services", "serviceType", unrecognized_service_configs, activation_params)

        return services

    def _report_unrecognized_configs(self, category: str, type_key: str, unrecognized_configs: List[dict],
                                     activation_params: LandscapeActivationParams = DEFAULT_LANDSCAPE_ACTIVATION_PARAMS):
        """
            Reports the declarations of the landscape that were not integrated, because no coordinator
            coupling was registered for their type.  An automation run only registers the couplings that
            it uses, so by default a declaration without a coupling is skipped with a warning.  When the
            activation parameters set 'require_all_declarations', the declarations are an error.

            :param category: The category of the declarations, 'devices', 'serial' or 'services'.
            :param type_key: The name of the item of a declaration that has its type, such as 'deviceType'.
            :param unrecognized_configs: The declarations that no registered coordinator coupling matched.
            :param activation_params: Activation parameters, 'require_all_declarations' decides if the
                                      declarations are an error.

            :raises ConfigurationError: When there are declarations without a coupling and the activation
                                        parameters set 'require_all_declarations'.
        """
        if len(unrecognized_configs) > 0:
            is_required = activation_params.require_all_declarations

            if is_required:
                msg_lines = [
                    "The landscape declares {} that no registered coordinator coupling integrates, by their '{}'.".format(
                        category, type_key),
                    "Register a coupling for each type, or activate without 'require_all_declarations'.",
                    "NOT INTEGRATED:"
                ]
            else:
                msg_lines = [
                    "The landscape declares {} that were skipped, no coordinator coupling is registered for their '{}'.".format(
                        category, type_key),
                    "SKIPPED:"
                ]

            for config_info in unrecognized_configs:
                config_type = config_info.get(type_key, None)
                config_host = config_info.get("host", None)
                config_name = config_info.get("name", None)
                msg_lines.append("    {}={} host={} name={}".format(type_key, repr(config_type), repr(config_host), repr(config_name)))

            msg = os.linesep.join(msg_lines)

            if is_required:
                raise ConfigurationError(msg)

            self.logger.warning(msg)

        return

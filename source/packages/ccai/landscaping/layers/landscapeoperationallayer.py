"""
    .. module:: landscapeoperationallayer
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the landscapeoperationallayer functionality.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Any, Dict, List, Optional, Union, TYPE_CHECKING

import os

from ccai.errors.xtraceback import format_exception
from ccai.errors.exceptions import CheckinError, CheckoutError, ConfigurationError

from ccai.interfaces.iexcludefilter import IExcludeFilter
from ccai.interfaces.iincludefilter import IIncludeFilter

from ccai.landscaping.coordinatorbase import DeviceNotFoundResult
from ccai.landscaping.layers.landscapinglayerbase import LandscapingLayerBase
from ccai.landscaping.layers.landscapeintegrationlayer import LandscapeIntegrationLayer
from ccai.landscaping.extensions.control.controlextension import ControlExtension
from ccai.landscaping.landscapedevice import LandscapeDevice
from ccai.landscaping.landscapedevicecluster import LandscapeDeviceCluster
from ccai.landscaping.clusters.nodecoordinatorbase import NodeCoordinatorBase

from ccai.landscaping.landscapeparameters import LandscapeActivationParams

if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape


class LandscapeOperationalLayer(LandscapingLayerBase):
    """
        Layer that manages operational state for landscape devices.  This layer operationalizes
        the devices, services and controls.  This layer also initiates first contact with the
        devices and services and validates that the configuration "contact" information provided
        is valid and devices can be contacted.
    """

    def __init__(self, lscape: "Landscape"):
        """
            Creates a :class:`LandscapeOperationalLayer` instance.

            :param lscape: The owning :class:`Landscape` object.
        """
        super().__init__(lscape)

        self._operational_clusters: Dict[str, LandscapeDeviceCluster] = {}

        self._operational_clusters_pool: Dict[str, LandscapeDeviceCluster] = {}
        self._operational_clusters_outstanding: Dict[str, LandscapeDeviceCluster] = {}

        self._operational_device_pool: Dict[str, LandscapeDevice] = {}
        self._operational_device_outstanding: Dict[str, LandscapeDevice] = {}

        self._operational_controlpoint_pool: Dict[str, ControlExtension] = {}
        self._operational_controlpoint_outstanding: Dict[str, ControlExtension] = {}

        # Set once the operational pools were filled from the integration layer, a device that a
        # coordinator discovers after that is added to the device pool when it is registered
        self._operational_pools_initialized = False

        return

    @property
    def available_clusters(self) -> Dict[str, LandscapeDeviceCluster]:
        """
            Provides a thread safe copy of clusters available for checkout.
        """
        cluster_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            cluster_table = self._operational_clusters_pool.copy()
        
        return cluster_table

    @property
    def available_devices(self) -> Dict[str, LandscapeDevice]:
        """
            Provides a thread safe copy of devices available for checkout.
        """
        device_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            device_table = self._operational_device_pool.copy()
        
        return device_table

    @property
    def available_control_points(self) -> Dict[str, ControlExtension]:
        """
            Provides a thread safe copy of control points available for checkout.
        """
        service_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            service_table = self._operational_controlpoint_pool.copy()

        return service_table

    @property
    def operational_clusters(self) -> Dict[str, LandscapeDeviceCluster]:
        """
            Provides a thread safe copy of the operational clusters table.
        """
        cluster_table = {}

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            cluster_table = self._operational_clusters.copy()
        
        return cluster_table

    def activate_coordinators(self, activation_params: LandscapeActivationParams):
        """
            Activates the coordinators by having them scan for devices in order to enhance the
            devices.
        """
        lscape = self.landscape

        layer_integ = lscape.layer_integration

        coordinators_for_services = layer_integ.coordinators_for_services
        for coord in coordinators_for_services.values():
            coord.activate(activation_params)

        coordinators_for_power = layer_integ.coordinators_for_power
        for coord in coordinators_for_power.values():
            coord.activate(activation_params)

        coordinators_for_serial = layer_integ.coordinators_for_serial
        for coord in coordinators_for_serial.values():
            coord.activate(activation_params)

        self._initialize_operational_pools()

        for device in self.available_devices.values():
            if device.is_configured_for_power:
                device.attach_to_power()

            if device.is_configured_for_serial:
                device.attach_to_serial()

        coordinators_for_devices = layer_integ.coordinators_for_devices
        for coord in coordinators_for_devices.values():
            coord.activate(activation_params)

        self.establish_connectivity(activation_params)

        return
    
    def checkin_cluster(self, cluster: LandscapeDeviceCluster):
        """
            Checkin clusters and associated devices to the operational pool.
        """

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            cname = cluster.name

            if cname not in self._operational_clusters_outstanding:
                err_msg_lines = [
                    f"Checkin of cluster '{cname}' that was not previously checked out.",
                    "AVAILABLE POOL:"
                ]

                cluster_name_list = [ncname for ncname in self._operational_clusters_pool.keys()]
                cluster_name_list.sort()
                for ncname in cluster_name_list:
                    err_msg_lines.append(f"    {ncname}")

                err_msg_lines.append("OUTSTANDING POOL:")
                cluster_name_list = [ncname for ncname in self._operational_clusters_outstanding.keys()]
                cluster_name_list.sort()
                for ncname in cluster_name_list:
                    err_msg_lines.append(f"    {ncname}")

                err_msg = os.linesep.join(err_msg_lines)
                raise CheckinError(err_msg)
        
            for node in cluster.nodes.values():
                did = node.identity
                del self._operational_device_outstanding[did]
                self._operational_device_pool[did] = node

            del self._operational_clusters_outstanding[cname]
            self._operational_clusters_pool[cname] = cluster
            
        return

    def checkin_device(self, device: LandscapeDevice):
        """
            Checkin devices to the operational pool.
        """
        
        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            dev_identity = device.identity

            if dev_identity not in self._operational_device_outstanding:
                err_msg_lines = [
                    f"Checkin of device '{dev_identity}' that was not previously checked out.",
                    "AVAILABLE POOL:"
                ]

                device_identity_list = [did for did in self._operational_device_pool.keys()]
                device_identity_list.sort()
                for did in device_identity_list:
                    err_msg_lines.append(f"    {did}")

                err_msg_lines.append("OUTSTANDING POOL:")
                device_identity_list = [did for did in self._operational_device_outstanding.keys()]
                device_identity_list.sort()
                for did in device_identity_list:
                    err_msg_lines.append(f"    {did}")

                err_msg = os.linesep.join(err_msg_lines)
                raise CheckinError(err_msg)
            
            del self._operational_device_outstanding[dev_identity]
            self._operational_device_pool[dev_identity] = device

        return

    def checkin_control_point(self, extension: ControlExtension, control_key: str):
        """
            Checkin control point (extension) to the operational pool.
        """

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            if control_key not in self._operational_controlpoint_outstanding:
                err_msg_lines = [
                    f"Checkin of control point '{control_key}' that was not previously checked out.",
                    "AVAILABLE POOL:"
                ]

                service_identity_list = [did for did in self._operational_controlpoint_pool.keys()]
                service_identity_list.sort()
                for did in service_identity_list:
                    err_msg_lines.append(f"    {did}")

                err_msg_lines.append("OUTSTANDING POOL:")
                service_identity_list = [did for did in self._operational_controlpoint_outstanding.keys()]
                service_identity_list.sort()
                for did in service_identity_list:
                    err_msg_lines.append(f"    {did}")

                err_msg = os.linesep.join(err_msg_lines)
                raise CheckinError(err_msg)

            del self._operational_controlpoint_outstanding[control_key]
            self._operational_controlpoint_pool[control_key] = extension

        return

    def checkin_discovered_device(self, identity: str, device: LandscapeDevice):
        """
            Adds a device that a coordinator discovered at run time to the operational device pool, so
            that it is available for checkout.  Called by
            :meth:`LandscapeIntegrationLayer.register_discovered_device` while it holds the landscape
            lock; coordinators call that method, not this one.  Before the operational pools are
            initialized nothing is done here, because the pools are then filled from the integrated
            devices, which already include the device.

            :param identity: The identity that the device is registered under.
            :param device: The discovered device.
        """

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            if self._operational_pools_initialized:
                if identity not in self._operational_device_pool and identity not in self._operational_device_outstanding:
                    self._operational_device_pool[identity] = device

        return

    def checkout_cluster(self, cluster: LandscapeDeviceCluster):
        """
            Checkout clusters and associated devices from the operational pool.
        """

        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:
            cname = cluster.name
            if cname not in self._operational_clusters:
                err_msg_lines = [
                    f"The cluster named '{cname}' does not exist.",
                    "EXISTING:"
                ]

                for exnames in self._operational_clusters:
                    err_msg_lines.append(f"    {exnames}")

                err_msg = os.linesep.join(err_msg_lines)
                raise CheckoutError(err_msg)
            
            if cname not in self._operational_clusters_pool:
                if cname not in self._operational_clusters_outstanding:
                    err_msg = f"The specified cluster '{cname}' was not found in the pool or outstanding clusters."
                    raise CheckoutError(err_msg)

                # Trying to checkout a cluster that has already been checked out
                err_msg = f"The specified cluster '{cname}' has already been checked out of the pool."
                raise CheckoutError(err_msg)

            # When we checkout a cluster, we have to make sure all of its devices
            # are available for checkout
            unavailable_nodes = []
            for node in cluster.nodes.values():
                node_identity = node.identity
                if node_identity not in self._operational_device_pool:
                    unavailable_nodes.append(node)

            if len(unavailable_nodes) > 0:
                err_msg_lines = [
                    f"Not all of the nodes are available for cluster '{cname}'.",
                    "UNAVAILABLE NODES:"
                ]
                for node in unavailable_nodes:
                    err_msg_lines.append(f"    {node.identity}")
                err_msg = os.linesep.join(err_msg_lines)
                raise CheckoutError(err_msg)

            # The cluster is available and all the devices are available, complete the checkout
            for node in cluster.nodes.values():
                node_identity = node.identity

                del self._operational_device_pool[node_identity]
                self._operational_device_outstanding[node_identity] = node

            del self._operational_clusters_pool[cname]
            self._operational_clusters_outstanding[cname] = cluster

        return

    def checkout_device(self, device: LandscapeDevice):
        """
            Checkout devices from the operational pool.
        """
        
        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:

            device_identity = device.identity

            if device_identity not in self._operational_device_pool:
                err_msg = f"The specified device '{device_identity}' is not available for checkout."
                raise CheckoutError(err_msg)

            del self._operational_device_pool[device_identity]
            self._operational_device_outstanding[device_identity] = device

        return

    def checkout_control_point(self, feature_name: str, **kwargs) -> ControlExtension:
        """
            Checkout control point (extension) from the operational pool.
        """

        extension = None
        lscape = self.landscape
        with lscape.begin_locked_landscape_scope() as locked:

            control_key = None
            if feature_name == "power":
                if "server" in kwargs and "outlet" in kwargs:
                    # Format: power: outlet=0 server='someserver'
                    # We sort keys to ensure deterministic order, but based on user request example "outlet" came before "server" or after?
                    # User request: "power: server='someserver' outlet=0'"
                    # But also: "f"{feature}: paramk=paramv paramk=paramv"" implies sorted or specific order.
                    # I will use sorted keys to be consistent and deterministic.

                    param_parts = []
                    for k, v in sorted(kwargs.items()):
                        param_parts.append(f"{k}={repr(v)}")

                    control_key = f"{feature_name}: {' '.join(param_parts)}"

            if control_key is None:
                # Generic fallback for other features like serial
                if len(kwargs) > 0:
                    param_parts = []
                    for k, v in sorted(kwargs.items()):
                        param_parts.append(f"{k}={repr(v)}")

                    control_key = f"{feature_name}: {' '.join(param_parts)}"

            if control_key is None:
                err_msg = f"Could not determine control key for feature '{feature_name}' with parameters {kwargs}."
                raise CheckoutError(err_msg)

            if control_key not in self._operational_controlpoint_pool:
                err_msg = f"The specified control point '{control_key}' is not available for checkout."
                raise CheckoutError(err_msg)

            extension = self._operational_controlpoint_pool[control_key]

            del self._operational_controlpoint_pool[control_key]
            self._operational_controlpoint_outstanding[control_key] = extension

        return extension

    def establish_connectivity(self, activation_params: LandscapeActivationParams):
        """
            Establishes connectivity for all device coordinators.  Each coordinator returns one
            result entry per device (see :meth:`CoordinatorBase.establish_connectivity`):

            * ``(host, ipaddr, status, stdout, stderr, exc)``: the device was found or contacted; the
              entry is a failure when it has an exception, a ``False`` status or a non-zero status.
            * :class:`DeviceNotFoundResult`: the configuration declares the device and the coordinator
              positively determined that it is not there.

            :param activation_params: Activation parameters used during initialization.

            :raises ConfigurationError: When a declared device was not found, the configuration declares
                                        a device that does not exist.  The message lists the devices that
                                        were not found and also the devices that failed, if any.
            :raises RuntimeError: When devices failed and no declared device was missing.

            With ``allow_missing_devices`` set in the activation parameters, the devices that were not
            found and the devices that failed are logged as errors instead of raised.
        """
        lscape = self.landscape

        layer_integ = lscape.layer_integration

        not_found = []
        failures = []

        # Each table is read when its turn comes, in the order services, power, serial, devices
        coordinator_table_names = [
            "coordinators_for_services",
            "coordinators_for_power",
            "coordinators_for_serial",
            "coordinators_for_devices"
        ]

        for table_name in coordinator_table_names:
            coord_table = getattr(layer_integ, table_name)
            for coord_key, coord in coord_table.items():
                results = coord.establish_connectivity(activation_params)
                self._classify_connectivity_results(coord_key, coord, results, not_found, failures)

        if len(not_found) > 0 or len(failures) > 0:
            errmsg_lines = []

            if len(not_found) > 0:
                errmsg_lines.extend([
                    "The landscape configuration declares devices that were not found while establishing connectivity.",
                    "Correct the declarations, or activate with 'allow_missing_devices'.",
                    "NOT FOUND:"
                ])
                for coord_key, coord, item in not_found:
                    coord_desc = "{} ({})".format(coord_key, type(coord).__name__)
                    errmsg_lines.append(f"    Device: {item.host} IP: {item.ipaddr} Coordinator: {coord_desc} Detail: {item.detail}")
            else:
                errmsg_lines.append("Errors encountered while establishing connectivity with the landscape.")

            if len(failures) > 0:
                errmsg_lines.append("FAILURES:")

                for item in failures:
                    host, ipaddr, status, stdout, stderr, exc = item
                    if exc is not None:
                        errmsg_lines.append(f"    Host: {host} IP: {ipaddr} Exception: {exc}")
                    else:
                        errmsg_lines.append(f"    Host: {host} IP: {ipaddr} Status: {status} Stderr: {stderr}")

            errmsg = os.linesep.join(errmsg_lines)

            # A declared device that was not found means the configuration is wrong, which is a
            # ConfigurationError, a device that was found but failed is a RuntimeError.  Both are
            # logged instead when missing devices are allowed.
            if activation_params.allow_missing_devices:
                self.logger.error(errmsg)
            elif len(not_found) > 0:
                raise ConfigurationError(errmsg)
            else:
                raise RuntimeError(errmsg)

        return
    
    def get_cluster_by_name(self, cluster_name: str) -> Union[LandscapeDeviceCluster, None]:
        """
            Retrieves a cluster by name from the operational layer.

            :param cluster_name: Name of the cluster to find.

            :returns: The matching cluster or ``None`` if not found.
            :rtype: Union[LandscapeDeviceCluster, None]
        """
        cluster = None

        lscape = self.landscape

        with lscape.begin_locked_landscape_scope() as locked:
            if cluster_name in self._operational_clusters:
                cluster = self._operational_clusters[cluster_name]
        
        return cluster

    def get_clusters(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None) -> List[LandscapeDeviceCluster]:
        """
            Gets a copy of the operational clusters list.
        """
        lscape = self.landscape

        candidate_clusters = None

        with lscape.begin_locked_landscape_scope() as locked:
            candidate_clusters = [dev for dev in self._operational_clusters.values()]
        
        selected_clusters = []

        # The candidates are walked in order so that the result keeps the declaration
        # order, whichever combination of filters is passed.
        if include_filters is None:
            selected_clusters = candidate_clusters
        else:
            for dev in candidate_clusters:
                for ifilter in include_filters:
                    if ifilter.should_include(dev):
                        selected_clusters.append(dev)
                        break

        if exclude_filters is not None:
            candidate_clusters = selected_clusters

            selected_clusters = []

            for dev in candidate_clusters:
                is_excluded = False
                for xfilter in exclude_filters:
                    if xfilter.should_exclude(dev):
                        is_excluded = True
                        break
                if not is_excluded:
                    selected_clusters.append(dev)

        return selected_clusters

    def overlay_toplogy(self, activation_params: LandscapeActivationParams):
        """
            Applies topology overlay information to the operational layer.

            :param activation_params: Activation parameters for the overlay.
        """
        lscape = self.landscape

        topology_info = lscape.layer_configuration.topology_info
        integ_layer = lscape.layer_integration

        if topology_info is not None:
            self._create_clusters(integ_layer, topology_info)

        self._operational_clusters_pool = self._operational_clusters.copy()

        return

    def validate_features(self, activation_params: LandscapeActivationParams):
        """
            Validates device feature availability if requested.

            :param activation_params: Activation parameters controlling validation.
        """
        if activation_params.validate_features:
            pass

        return
    
    def validate_topology(self, activation_params: LandscapeActivationParams):
        """
            Validates topology information if requested.

            :param activation_params: Activation parameters controlling validation.
        """
        if activation_params.validate_topology:
            pass

        return

    def _classify_connectivity_results(self, coord_key: str, coord: Any, results: List[Any],
                                       not_found: List[tuple], failures: List[tuple]):
        """
            Sorts the connectivity results of a coordinator into the devices that were not found and
            the devices that failed.

            :param coord_key: The integration key of the coordinator in the coordinator table.
            :param coord: The coordinator that returned the results.
            :param results: The result entries returned by the coordinator's ``establish_connectivity``.
            :param not_found: The list that the ``(coord_key, coord, DeviceNotFoundResult)`` entries are
                              appended to.
            :param failures: The list that the failed ``(host, ipaddr, status, stdout, stderr, exc)``
                             entries are appended to.
        """
        for item in results:
            if isinstance(item, DeviceNotFoundResult):
                not_found.append((coord_key, coord, item))
            else:
                host, ipaddr, status, stdout, stderr, exc = item
                if exc is not None:
                    failures.append(item)
                elif status is not None:
                    if isinstance(status, bool):
                        if not status:
                            failures.append(item)
                    elif status != 0:
                        failures.append(item)

        return

    def _create_clusters(self, integ_layer: LandscapeIntegrationLayer, topology_info: Dict[str, Any]):
        """
            Creates operational clusters from topology configuration.

            :param integ_layer: Integration layer providing device groups.
            :param topology_info: Topology configuration dictionary.
        """
        table_of_device_groups = integ_layer.integrated_device_groups

        # ================= EXAMPLE ===================
        #
        #   - name: primary
        #     group: cluster/primary
        #     nodes:
        #         - mwalker-smbtest-green
        #         - mwalker-smbtest-orange
        #         - mwalker-smbtest-red
        #     spares:
        #         - mwalker-smbtest-yellow

        if "clusters" in topology_info:
            clusters = topology_info["clusters"]
            for cinfo in clusters:
                cname = cinfo["name"]
                group_name = cinfo["group"]

                nodes = []
                if "nodes" in cinfo:
                    nodes = cinfo["nodes"]
                
                spares = []
                if "spares" in cinfo:
                    spares = cinfo["spares"]

                if group_name in table_of_device_groups:
                    cgroup = table_of_device_groups[group_name]

                    coordinator: NodeCoordinatorBase = cgroup.coordinator
                    cluster = coordinator.create_cluster_for_devices(cname, cgroup, nodes, spares)

                    try:
                        cluster.enhance_metadata()
                    except Exception as xcpt:
                        errmsg_lines = [
                            "Error while attempting to enhance the metadata for a cluster.",
                            "EXCEPTION:"
                        ]

                        errmsg_lines.append(format_exception(xcpt))

                        errmsg = os.linesep.join(errmsg_lines)
                        raise RuntimeError(errmsg)

                    self._operational_clusters[cname] = cluster
        
        return

    def _initialize_operational_pools(self):
        """
            Initializes the operational pools from the integration layer.
        """
        lscape = self.landscape
        integ_layer = lscape.layer_integration

        # The pool is filled and marked as initialized under the landscape lock, so that a device
        # registered by a coordinator at the same time either is in the integrated devices that are
        # copied here or is added to the pool by its registration
        with lscape.begin_locked_landscape_scope() as locked:
            self._operational_device_pool = integ_layer.integrated_devices.copy()
            self._operational_pools_initialized = True

        self._operational_controlpoint_pool = {}

        coordinators_for_services = integ_layer.coordinators_for_services
        for svc_coord in coordinators_for_services.values():
            if hasattr(svc_coord, "creates_control_extensions") and svc_coord.creates_control_extensions:
                extensions = svc_coord.get_control_extensions()
                for key, ext in extensions:
                    self._operational_controlpoint_pool[key] = ext

        coordinators_for_power = integ_layer.coordinators_for_power
        for pwr_coord in coordinators_for_power.values():
            if hasattr(pwr_coord, "creates_control_extensions") and pwr_coord.creates_control_extensions:
                extensions = pwr_coord.get_control_extensions()
                for key, ext in extensions:
                    self._operational_controlpoint_pool[key] = ext

        coordinators_for_serial = integ_layer.coordinators_for_serial
        for serial_coord in coordinators_for_serial.values():
            if hasattr(serial_coord, "creates_control_extensions") and serial_coord.creates_control_extensions:
                extensions = serial_coord.get_control_extensions()
                for key, ext in extensions:
                    self._operational_controlpoint_pool[key] = ext

        return

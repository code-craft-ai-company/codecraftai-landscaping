"""
    .. module:: landscape
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the :class:`Landscape` class which is used to work with automation resources.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>

"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []



from typing import Dict, List, Optional, Union

import inspect
from ccai.xmodules.xlogging.enhancedloggers import getEnhancedLogger
import os
import threading

from ccai.errors.exceptions import SemanticError

from ccai.interfaces.addressplane import AddressPlane

from ccai.landscaping.config.vpnproviderentry import VPNProviderEntry

from ccai.thisapp.contextpaths import ContextPaths
from ccai.thisapp.wellknown import ThisApplicationSingleton

from ccai.interfaces.iexcludefilter import IExcludeFilter
from ccai.interfaces.iincludefilter import IIncludeFilter

from ccai.landscaping.layers.landscapeconfigurationlayer import LandscapeConfigurationLayer
from ccai.landscaping.layers.landscapeinstallationlayer import LandscapeInstallationLayer
from ccai.landscaping.layers.landscapeintegrationlayer import LandscapeIntegrationLayer
from ccai.landscaping.layers.landscapeoperationallayer import LandscapeOperationalLayer
from ccai.landscaping.layers.topologyintegrationlayer import TopologyIntegrationLayer

from ccai.landscaping.landscapeparameters import (
    LandscapeActivationParams,
    DEFAULT_LANDSCAPE_ACTIVATION_PARAMS,
)
from ccai.landscaping.landscapedevice import LandscapeDevice
from ccai.landscaping.landscapedevicecluster import LandscapeDeviceCluster
from ccai.landscaping.extensions.control.controlextension import ControlExtension
from ccai.landscaping.landscapeservice import LandscapeService

from ccai.testbase.coupling.integrationcoupling import IntegrationCoupling

from ccai.xmodules.xthreading.lockscopes import LockedScope, UnLockedScope


class Landscape:
    """
        The base class for all derived :class:`Landscape` objects.  The :class:`Landscape`
        object is a singleton object that provides access to the resources and test
        environment level methods.  The functionality of the :class:`Landscape` object is setup
        so it can be transitioned through activation stages:
        
        * Configuration
        * Integration
        * Operational

        The different phases of operation of the landscape allow it to be used for a wider variety
        of purposes from commandline configuration and maintenance operations, persistent services
        and automation run functionality.

        The activation stages or levels of the :class:`Landscape` object are implemented using
        a python MixIn pattern in order to ensure that individual layers can be customized
        using object inheritance while at the same time keeping the object hierarchy simple.

        ..note: The :class:`Landscape` object constructor utilizes the `super` keyword for calling
                the mixin layer constructors using method resolution order or `mro`.  In order for
                `super` to work correctly all objects in the hierarchy should also provide a
                constructor and should also utilize `super`.  This is true also for objects that
                only inherit from :class:`object`. Should you need to create a custom layer override
                object, you must ensure the proper use of `super` in its constructor.
    """

    this_app = ThisApplicationSingleton()
    context = this_app.context
    logger = getEnhancedLogger()
    landscape_lock = threading.RLock()

    landscape_type = None
    interactive_mode: bool = False
    instance = None
    instance_initialized = False
    configuring_thread_id = None

    _configured_gate: threading.Event = threading.Event()
    _integration_gate: threading.Event = None
    _operational_gate: threading.Event = None

    def __new__(cls):
        """
            Constructs new instances of the Landscape object from the :class:`Landscape`
            type or from a derived type that is found in the module specified in the
            'MJR_CONFIG_EXTENSION_POINTS_MODULE' environment variable and overloading
            the 'get_landscape_type' method.
        """

        if Landscape.landscape_type is None:
            if Landscape.instance is None:
                Landscape.instance = super(Landscape, cls).__new__(cls)
        elif Landscape.instance is None:
            Landscape.instance = super(Landscape, cls.landscape_type).__new__(cls.landscape_type)

        return Landscape.instance

    def __init__(self):
        """
            Creates an instance or reference to the :class:`Landscape` singleton object.  On the first call to this
            constructor the :class:`Landscape` object is initialized and the landscape configuration is loaded.
        """

        # We are a singleton so we only want the intialization code to run once
        with self.begin_locked_landscape_scope() as lkscope:

            if not Landscape.instance_initialized:
                # The initialization is claimed while the lock is held, so that only one thread
                # runs it.  The claim is given back below if the initialization does not finish.
                Landscape.instance_initialized = True

                init_succeeded = False
                try:
                    with self.begin_unlocked_landscape_scope() as ulkscope:

                        self._validate_init_caller()

                        self._layer_install: LandscapeInstallationLayer = None
                        self._layer_configuration: LandscapeConfigurationLayer = None
                        self._layer_integration: LandscapeIntegrationLayer = None
                        self._layer_operational: LandscapeOperationalLayer = None
                        self._topology_description: TopologyIntegrationLayer = None

                        self._landscape_configure_complete = False
                        self._landscape_integrate_complete = False
                        self._landscape_startup_complete = False

                        # We create our configuration layers in initialize_state to allow for overrides
                        self._initialize_state()

                        super().__init__()

                        init_succeeded = True
                finally:
                    if not init_succeeded:
                        # No exception is handled here.  The caller was rejected or the initialization
                        # failed, so the half initialized object must not be kept as the singleton,
                        # the next call has to create and initialize a new one.
                        Landscape.instance_initialized = False
                        Landscape.instance = None

        return
    
    @property
    def credential_manager(self):
        """
            Returns the credential manager in use by the Landscape.
        """
        return self._layer_configuration.credential_manager

    @property
    def layer_configuration(self):
        """
            Gets the configuration layer for the current Landscape.
        """
        return self._layer_configuration

    @property
    def layer_install(self):
        """
            Gets the installation layer for the current Landscape.
        """
        return self._layer_install
    
    @property
    def layer_integration(self):
        """
            Gets the integration layer for the current Landscape.
        """
        return self._layer_integration
    
    @property
    def layer_operational(self):
        """
            Gets the operational layer for the current Landscape.
        """
        return self._layer_operational

    @property
    def vpn_default_plane(self) -> AddressPlane:
        """
            Returns the landscape's default :class:`AddressPlane` parsed
            from the ``vpn.default_plane`` field, or
            :attr:`AddressPlane.PUBLIC` when no ``vpn:`` block is
            present.

            :returns: The landscape-wide default :class:`AddressPlane`.
        """
        rtnval = self._layer_configuration.vpn_default_plane
        return rtnval

    @property
    def vpn_providers(self) -> List[VPNProviderEntry]:
        """
            Returns the landscape-level VPN provider list. Empty when
            the landscape configuration omits the ``vpn:`` block.

            :returns: A list of :class:`VPNProviderEntry` records.
        """
        rtnval = self._layer_configuration.vpn_providers
        return rtnval

    @property
    def vpn_block_present(self) -> bool:
        """
            Returns ``True`` when the loaded landscape configuration
            contained a top-level ``vpn:`` block.

            :returns: Whether the landscape has VPN configuration.
        """
        rtnval = self._layer_configuration.vpn_block_present
        return rtnval

    @property
    def installed_integration_couplings(self) -> Dict[str, IntegrationCoupling]:
        """
            Returns a table of the installed integration couplings found.
        """
        return self._layer_install.installed_integration_couplings

    def activate_configuration(self, *, activation_params: LandscapeActivationParams=DEFAULT_LANDSCAPE_ACTIVATION_PARAMS) -> None:
        """
            Called once at the beginning of the lifetime of a Landscape derived type in order
            to load the landscape, topology and runtime information.  
        """

        thisType = type(self)

        retry_activation = False

        with self.begin_locked_landscape_scope() as lkscope:

            if thisType.configuring_thread_id is None:
                init_thread = threading.current_thread()
                thisType.configuring_thread_id = init_thread.ident

                configure_succeeded = False
                try:
                    # We don't need to hold the landscape lock while initializing
                    # the Landscape because no threads calling the constructor can
                    # exit without the landscape initialization being finished.
                    with self.begin_unlocked_landscape_scope() as ulkscope:

                        self._layer_configuration.load_landscape(activation_params)

                        self._layer_configuration.load_topology(activation_params)

                        log_configuration_declarations = thisType.this_app.context.lookup(
                            ContextPaths.BEHAVIORS_LOG_CONFIGURATION, True
                        )
                        if log_configuration_declarations:
                            # The output directory is optional, so it is looked up before it is expanded
                            log_to_directory = thisType.this_app.context.lookup(ContextPaths.OUTPUT_DIRECTORY)
                            if log_to_directory is not None:
                                log_to_directory = os.path.abspath(
                                    os.path.expanduser(
                                        os.path.expandvars(log_to_directory)
                                    )
                                )
                                self._layer_configuration.record_configuration(log_to_directory)

                        self._layer_configuration.initialize_credentials()

                        # The environment hook of the coordinator couplings is not called here.  The
                        # test sequencer calls it, once, for the couplings that it registers, after
                        # their 'attach_to_framework' (see LandscapeTestJob.fire_attach_to_environment).

                        self._landscape_configure_complete = True
                        configure_succeeded = True

                        # Set the landscape_initialized even to allow other threads to use the APIs of the Landscape object
                        self._configured_gate.set()
                finally:
                    if not configure_succeeded:
                        # No exception is handled here, the failure continues on to the caller.  The claim
                        # on the configuration is given up so that a later call can try again, and the
                        # threads that are waiting on this attempt are woken up rather than left waiting
                        # forever on a gate that would never be set.
                        failed_gate = thisType._configured_gate
                        thisType._configured_gate = threading.Event()
                        thisType.configuring_thread_id = None
                        failed_gate.set()
            else:
                waiting_gate = thisType._configured_gate

                # Don't hold the landscape like while we wait for the
                # landscape to be initialized
                with self.begin_unlocked_landscape_scope() as ulkscope:

                    # Because the landscape is a global singleton and because
                    # we were not the first thread to call the contructor, wait
                    # for the first calling thread to finish initializing the
                    # Landscape before we return and try to use the returned
                    # Landscape reference
                    waiting_gate.wait()

                # If the attempt that we waited on failed, its gate was replaced.  This call then
                # makes its own attempt, so that it either configures the landscape or raises.
                retry_activation = thisType._configured_gate is not waiting_gate

        if retry_activation:
            self.activate_configuration(activation_params=activation_params)

        return
    
    def activate_integration(self, *, activation_params: LandscapeActivationParams=DEFAULT_LANDSCAPE_ACTIVATION_PARAMS) -> None:
        """
            Called in order to mark the configuration process as complete in order
            for the activation stage to begin and to make the activation level methods
            callable.
        """
        thisType = type(self)

        retry_activation = False

        with self.begin_locked_landscape_scope() as lkscope:

            if thisType._integration_gate is None:
                thisType._integration_gate = threading.Event()
                thisType._integration_gate.clear()

                integrate_succeeded = False
                try:
                    # We don't need to hold the landscape lock while initializing
                    # the Landscape because no threads calling the constructor can
                    # exit without the landscape initialization being finished.
                    with self.begin_unlocked_landscape_scope() as ulkscope:

                        self._layer_integration.initialize_landscape(activation_params)

                        self._landscape_integrate_complete = True
                        integrate_succeeded = True

                        self._integration_gate.set()
                finally:
                    if not integrate_succeeded:
                        # No exception is handled here, the failure continues on to the caller.  The gate
                        # is given up so that a later call can try again, and the threads that are waiting
                        # on this attempt are woken up rather than left waiting forever.
                        failed_gate = thisType._integration_gate
                        thisType._integration_gate = None
                        failed_gate.set()

            else:
                waiting_gate = thisType._integration_gate

                # Don't hold the landscape like while we wait for the
                # landscape to be activated
                with self.begin_unlocked_landscape_scope() as ulkscope:

                    # Because the landscape is a global singleton and because
                    # we were not the first thread to call the activate method,
                    # wait for the first calling thread to finish activating the
                    # Landscape before we return allowing other use of the Landscape
                    # singleton
                    waiting_gate.wait()

                # If the attempt that we waited on failed, its gate was given up.  This call then
                # makes its own attempt, so that it either integrates the landscape or raises.
                retry_activation = thisType._integration_gate is not waiting_gate

        if retry_activation:
            self.activate_integration(activation_params=activation_params)

        return

    def activate_operations(self, *, activation_params: LandscapeActivationParams=DEFAULT_LANDSCAPE_ACTIVATION_PARAMS) -> None:
        """
            Activates the operational layer of the landscape.  This will cause
            coordinators to enhance devices, establish connectivity and validate
            topology and features.

            :param activation_params: Optional activation parameters controlling
            the activation process.
        """

        thisType = type(self)

        retry_activation = False

        with self.begin_locked_landscape_scope() as lkscope:

            if thisType._operational_gate is None:
                thisType._operational_gate = threading.Event()
                thisType._operational_gate.clear()

                startup_succeeded = False
                try:
                    # We don't need to hold the landscape lock while initializing
                    # the Landscape because no threads calling the constructor can
                    # exit without the landscape initialization being finished.
                    with self.begin_unlocked_landscape_scope() as ulkscope:

                        # Activate the coordinators to have them enhance the devices and also
                        # link up devices with dependent extensions
                        self._layer_operational.activate_coordinators(activation_params)

                        self._layer_operational.overlay_toplogy(activation_params)

                        self._layer_operational.validate_features(activation_params)

                        self._layer_operational.validate_topology(activation_params)

                        startup_succeeded = True

                        self._operational_gate.set()
                finally:
                    if not startup_succeeded:
                        # No exception is handled here, the failure continues on to the caller.  The gate
                        # is given up so that a later call can try again, and the threads that are waiting
                        # on this attempt are woken up rather than left waiting forever.
                        failed_gate = thisType._operational_gate
                        thisType._operational_gate = None
                        failed_gate.set()

            else:
                waiting_gate = thisType._operational_gate

                # Don't hold the landscape like while we wait for the
                # landscape to be activated
                with self.begin_unlocked_landscape_scope() as ulkscope:

                    # Because the landscape is a global singleton and because
                    # we were not the first thread to call the activate method,
                    # wait for the first calling thread to finish activating the
                    # Landscape before we return allowing other use of the Landscape
                    # singleton
                    waiting_gate.wait()

                # If the attempt that we waited on failed, its gate was given up.  This call then
                # makes its own attempt, so that it either activates the landscape or raises.
                retry_activation = thisType._operational_gate is not waiting_gate

        if retry_activation:
            self.activate_operations(activation_params=activation_params)

        return

    def begin_locked_landscape_scope(self) -> "LockedScope":
        """
            Method that creates a locked scope for this device.
        """
        lkd_scope = LockedScope(self.landscape_lock)
        return lkd_scope

    def begin_unlocked_landscape_scope(self) -> "UnLockedScope":
        """
            Method that creates an unlocked scope for this device.
        """
        unlkd_scope = UnLockedScope(self.landscape_lock)
        return unlkd_scope
    
    def checkin_cluster(self, cluster: LandscapeDeviceCluster):
        """
            Checkin clusters and associated devices to the operational pool.
        """
        self.layer_operational.checkin_cluster(cluster)
        return

    def checkin_device(self, device: LandscapeDevice):
        """
            Checkin devices to the operational pool.
        """
        self.layer_operational.checkin_device(device)
        return

    def checkin_control_point(self, extension: ControlExtension, control_key: str):
        """
            Checkin control point (extension) to the operational pool.
        """
        self.layer_operational.checkin_control_point(extension, control_key)
        return

    def checkout_cluster(self, cluster: LandscapeDeviceCluster):
        """
            Checkout clusters and associated devices from the operational pool.
        """
        self.layer_operational.checkout_cluster(cluster)
        return
    
    def checkout_device(self, device: LandscapeDevice):
        """
            Checkout devices from the operational pool.
        """
        self.layer_operational.checkout_device(device)
        return

    def checkout_control_point(self, feature_name: str, **kwargs) -> ControlExtension:
        """
            Checkout control point (extension) from the operational pool.
        """
        extension = self.layer_operational.checkout_control_point(feature_name, **kwargs)
        return extension

    def get_cluster_by_name(self, cluster_name: str) -> Union[LandscapeDeviceCluster, None]:
        """
            Gets a cluster by name.
        """
        cluster = self.layer_operational.get_cluster_by_name(cluster_name)
        return cluster

    def get_clusters(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None):
        """
            Gets a copy of the operational clusters list.
        """
        selected_clusters = self.layer_operational.get_clusters(include_filters=include_filters, exclude_filters=exclude_filters)
        return selected_clusters

    def get_device_configs(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None) -> List[dict]:
        """
            Returns a list of device configuration dictionaries.

            :param include_filters: Optional include filters for selecting devices.
            :param exclude_filters: Optional exclude filters for removing devices.

            :returns: A list of configuration dictionaries.
        """
        selected_device_configs = self.layer_configuration.get_device_configs(include_filters=include_filters, exclude_filters=exclude_filters)
        return selected_device_configs

    def get_devices(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None) -> List[LandscapeDevice]:
        """
            Gets a copy of the integrated devices list.
        """
        selected_devices = self.layer_integration.get_devices(include_filters=include_filters, exclude_filters=exclude_filters)
        return selected_devices

    def get_services(self, include_filters: Optional[List[IIncludeFilter]]=None, exclude_filters: Optional[List[IExcludeFilter]]=None) -> List[LandscapeService]:
        """
            Gets a copy of the integrated services list.

            :param include_filters: Optional include filters for selecting services.
            :param exclude_filters: Optional exclude filters for removing services.

            :returns: A list of integrated services.
        """
        selected_services = self.layer_integration.get_services(include_filters=include_filters, exclude_filters=exclude_filters)
        return selected_services

    def orchestrate_configure_devices(self):
        """
            Called during orchestration operations in order to establish the initial configuration of devices.
        """
        return

    def _initialize_state(self):
        """
            Initialize the overrideable state of the Landscape object
        """
        
        self._layer_install: LandscapeInstallationLayer = LandscapeInstallationLayer(self)
        self._layer_configuration: LandscapeConfigurationLayer = LandscapeConfigurationLayer(self)
        self._layer_integration: LandscapeIntegrationLayer = LandscapeIntegrationLayer(self)
        self._layer_operational: LandscapeOperationalLayer = LandscapeOperationalLayer(self)
        self._topology_description: TopologyIntegrationLayer = TopologyIntegrationLayer(self)

        return
    
    def _validate_init_caller(self):
        """
            Validates that the :class:`Landscape` constructor was invoked by the
            :func:`LandscapeSingleton` helper and not directly by user code.
        """

        stack = inspect.stack()

        caller_func_name = None

        try:
            for uidx in range(2, len(stack)):
                caller_stack = stack[uidx]
                caller_func_name = caller_stack.frame.f_code.co_name
                if caller_func_name != "__init__":
                    break
        except IndexError:
            # A stack shallower than expected leaves 'caller_func_name' as None or '__init__', which the check below rejects.
            pass
        
        if caller_func_name != "LandscapeSingleton":
            errmsg = (
                "The `Landscape` object should only be instantiated from "
                "`LandscapeSingleton` function located in the "
                "`ccai.landscaping.wellknown` module."
            )
            raise SemanticError(errmsg)
        
        return

    

def startup_landscape(activation_params: LandscapeActivationParams=DEFAULT_LANDSCAPE_ACTIVATION_PARAMS,
        interactive: Optional[bool]=None) -> Landscape:
    """
        Startup the landscape outside of a testrun.
    """

    from ccai.landscaping.wellknown import LandscapeSingleton

    interactive_mode = False
    if interactive is not None:
        interactive_mode = interactive

    # ==================== Landscape Initialization =====================
    # The first stage of standing up the test landscape is to create and
    # initialize the Landscape object.  If more than one thread calls the
    # constructor of the Landscape, object, the other thread will block
    # until the first called has initialized the Landscape and released
    # the gate blocking other callers.

    # When the landscape object is first created, it spins up in configuration
    # mode, which allows consumers consume and query the landscape configuration
    # information.
    lscape = LandscapeSingleton()
    lscape.interactive_mode = interactive_mode

    lscape.activate_configuration(activation_params=activation_params)

    # After all the coordinators have had an opportunity to register with the
    # 'landscape' object, transition the landscape to the activated 'phase'
    lscape.activate_integration(activation_params=activation_params)

    # Finalize the activation process and transition the landscape
    # to fully active where all APIs are available.
    lscape.activate_operations(activation_params=activation_params)

    return lscape

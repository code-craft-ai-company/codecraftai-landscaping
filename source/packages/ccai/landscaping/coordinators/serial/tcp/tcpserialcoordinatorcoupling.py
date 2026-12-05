"""
    .. module:: serialcoordinatorcoupling
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Contains a TcpSerialCoordinatorCoupling object to use for working with standard
    serial agent types.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Any, Dict, List, Tuple, TYPE_CHECKING

from ccai.landscaping.coupling.coordinatorcoupling import CoordinatorCoupling
from ccai.landscaping.integrationclasses import INTEGRATION_CLASS_NETWORK_TCPSERIAL
from ccai.landscaping.coordinators.serial.tcp.tcpserialcoordinator import TcpSerialCoordinator

from ccai.landscaping.constants import StartupLevel

# Types imported only for type checking purposes
if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape

def is_tcp_serial_type(config_info) -> bool:
    """
        Determines if the given configuration corresponds to a TCP serial device.

        :param config_info: Device configuration dictionary.

        :returns: ``True`` if the serial type matches the TCP integration class.
    """

    is_sst = False

    if "serialType" in config_info:
        stval = config_info["serialType"]
        if stval == INTEGRATION_CLASS_NETWORK_TCPSERIAL:
            is_sst = True

    return is_sst

class TcpSerialCoordinatorCoupling(CoordinatorCoupling):
    """
        The TcpSerialCoordinatorCoupling handle the requirement registration for the SSH coordinator.
    """

    integration_root: str = "apod"
    integration_section: str = "serial"
    integration_leaf: str = "serialType"
    integration_class: str = INTEGRATION_CLASS_NETWORK_TCPSERIAL

    def __init__(self, *args, **kwargs):
        """
            The default contructor for an :class:`TcpSerialCoordinatorIntegration`.
        """
        super().__init__(*args, **kwargs)
        return

    @classmethod
    def attach_to_framework(cls, **kwargs):
        """
            Attaches this coupling to the test framework and registers it as an
            integration dependency when the landscape declares a matching item.

            Registration MUST happen in the framework-attachment phase: the
            landscape's ``activate_integration`` step (which runs between
            framework attachment and environment attachment) consults the
            registered couplings to decide which coordinators to create -- a
            coupling that waits for ``attach_to_environment`` registers too
            late and its devices are silently never created.
        """

        landscape = kwargs["landscape"]
        cls.landscape = landscape
        layer_config = landscape.layer_configuration

        serial_list = layer_config.get_serial_configs()
        if len(serial_list) > 0:
            supported_serial_list = [sconf for sconf in filter(is_tcp_serial_type, serial_list)]

            if len(supported_serial_list) > 0:
                layer_integ = landscape.layer_integration
                layer_integ.register_integration_dependency(cls)

        return

    @classmethod
    def collect_resources(cls):
        """
            This API is called so the `IntegrationCoupling` can connect with a resource management
            system and gain access to the resources required for the automation run.

            :raises :class:`mojo.xmods.exceptions.ResourceError`:
        """
        return

    @classmethod
    def create_coordinator(cls, landscape: "Landscape") -> object:
        """
            This API is called so that the landscape can create a coordinator for a given integration role.
        """
        cls.coordinator = TcpSerialCoordinator(landscape)
        return cls.coordinator

    @classmethod
    def declare_precedence(cls) -> int:
        """
            This API is called so that the IntegrationCoupling can declare an ordinal precedence that should be
            utilized for bringing up its integration state.
        """
        # We need to call the base class, it sets the 'logger' member
        return StartupLevel.Serial

    @classmethod
    def diagnostic(cls, label: str, level: int, diag_folder: str):
        """
            The API is called by the :class:`akit.sequencer.Sequencer` object when the automation sequencer is
            building out a diagnostic package at a diagnostic point in the automation sequence.  Example diagnostic
            points are:

            * pre-run
            * post-run

            Each diagnostic package has its own storage location so derived :class:`akit.scope.ScopeCoupling` objects
            can simply write to their specified output folder.

            :param label: The label associated with this diagnostic.
            :param level: The maximum diagnostic level to run dianostics for.
            :param diag_folder: The output folder path where the diagnostic information should be written.
        """
        return

    @classmethod
    def establish_connectivity(cls, allow_missing_devices: bool=False) -> Tuple[List[str], dict]:
        """
            This API is called so the `IntegrationCoupling` can establish connectivity with any compute or storage
            resources.

            :returns: A tuple with a list of error messages for failed connections and dict of connectivity
            reports for devices devices based on the coordinator.
        """

        config_errors = []
        scan_results = {}

        return config_errors, scan_results

    @classmethod
    def establish_presence(cls) -> Tuple[List[str], dict]:
        """
            This API is called so the `IntegrationCoupling` can establish presence with any compute or storage
            resources.

            :returns: A tuple with a list of error messages for failed connections and dict of connectivity
            reports for devices devices based on the coordinator.
        """
        return

    @classmethod
    def validate_item_configuration(cls, item_info: Dict[str, Any]) -> Tuple[List[str], List[str]]:
        """
            Validate the item configuration.
        """
        errors = []
        warnings = []
        
        if "host" not in item_info:
            errmsg = "Serial configuration 'network/tcpserial' must have a 'host' field."
            errors.append(errmsg)

        if "port" not in item_info:
            warnmsg = "Device configuration 'network/tcpserial' should have a 'port' field."
            warnings.append(warnmsg)

        return errors, warnings

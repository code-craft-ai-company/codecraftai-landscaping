"""
    .. module:: pinodecoordinator
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Contains the PiNodeCoordinator which is used for managing connectivity with raspberry
    pi computer nodes in a raspberry pi cluster.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []



from typing import Any, Dict, Optional, TYPE_CHECKING

import weakref

from ccai.credentials.basecredential import BaseCredential
from ccai.landscaping.clusters.nodecoordinatorbase import NodeCoordinatorBase

from ccai.landscaping.clusters.constants import INTEGRATION_CLASS_FOR_RASPBERRYPI_NODE
from ccai.landscaping.clusters.raspberrypi.pinode import PiNode
from ccai.landscaping.clusters.raspberrypi.picluster import PiCluster

from ccai.landscaping.coordinators.ssh.sshcoordinator import INTEGRATION_CLASS_NETWORK_SSH
from ccai.landscaping.extensions.protocol.sshprotocolextension import SshProtocolExtension, get_host_key_options

if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape

class PiNodeCoordinator(NodeCoordinatorBase):
    """
        The :class:`LinuxPoolCoordinator` creates a pool of agents that can be used to
        coordinate the interop activities of the automation process and remote Linux
        client.
    """

    INTEGRATION_CLASS = INTEGRATION_CLASS_FOR_RASPBERRYPI_NODE
    CLIENT_TYPE = PiNode
    CLUSTER_TYPE = PiCluster

    # pylint: disable=attribute-defined-outside-init

    def __init__(self, lscape: "Landscape", *args, **kwargs):
        """
            Creates a new :class:`PiNodeCoordinator`.

            :param lscape: The :class:`Landscape` this coordinator manages.
        """
        super().__init__(lscape, *args, **kwargs)
        return

    def create_ssh_agent(self, device: PiNode, device_info: Dict[str, Any], host: str, cred: BaseCredential,
                         users: Optional[dict] = None, port: int = 22, pty_params: Optional[dict] = None):
        """
            Creates and attaches an :class:`SshProtocolExtension` to a :class:`PiNode`.

            :param device: The Pi node to attach the agent to.
            :param device_info: Configuration information for the node.
            :param host: Host name or IP address of the node.
            :param cred: Credential used for authentication.
            :param users: Optional dictionary of user account information.
            :param port: SSH port number to use.
            :param pty_params: Optional PTY parameters.
        """

        coord_ref = weakref.ref(self)
        device_ref = weakref.ref(device)

        jump = device_info.get("jump", None)

        # The host key of the device is checked, unless its configuration, or the landscape-wide
        # default in the 'apod.environment' section, opts out of it
        host_key_defaults = self.landscape.layer_configuration.get_host_key_defaults()
        verify_host_keys, known_hosts_path = get_host_key_options(device_info, host_key_defaults)

        ssh_ext = SshProtocolExtension(host, cred, users=users, port=port, jump=jump, pty_params=pty_params,
                                       verify_host_keys=verify_host_keys, known_hosts_path=known_hosts_path)
        ssh_ext.initialize(coord_ref, device_ref, host, host, device_info)

        device.attach_extension(INTEGRATION_CLASS_NETWORK_SSH, ssh_ext)
        return
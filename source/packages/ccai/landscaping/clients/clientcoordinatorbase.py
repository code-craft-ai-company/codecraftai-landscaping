"""
    .. module:: clientcoordinatorbase
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module contains the :class:`ClientCoordinatorBase` object which is a base
    class for objects create and manage client objects.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>

"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []



from typing import Any, Dict, List, Optional, Tuple, Union, TYPE_CHECKING

import os
import pprint

from ccai.errors.exceptions import ConfigurationError, AbstractMethodError

from ccai.credentials.basecredential import BaseCredential
from ccai.landscaping.friendlyidentifier import FriendlyIdentifier

from ccai.landscaping.coordinatorbase import CoordinatorBase, resolve_user_credentials
from ccai.landscaping.landscapeparameters import LandscapeActivationParams
from ccai.landscaping.landscapedevice import LandscapeDevice

from ccai.landscaping.clients.clientbase import ClientBase


if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape


def format_client_configuration_error(message, next_dev_config):
    """
        Takes an error message and an client configuration info dictionary and
        formats a configuration error message.
    """
    error_lines = [
        message,
        "DEVICE:"
    ]

    dev_repr_lines = pprint.pformat(next_dev_config, indent=4).splitlines(False)
    for dline in dev_repr_lines:
        error_lines.append("    " + dline)
    
    errmsg = os.linesep.join(error_lines)
    return errmsg

class ClientCoordinatorBase(CoordinatorBase):
    """
        The :class:`BaseClientPoolCoordinator` creates a pool of agents that can be used to
        coordinate the interop activities of the automation process and remote OSX
        client.
    """
    # pylint: disable=attribute-defined-outside-init

    INTEGRATION_CLASS = ""
    CLIENT_TYPE = ClientBase

    MUST_INCLUDE_SSH = False

    def __init__(self, lscape: "Landscape", *args, **kwargs):
        """
            Initializes the coordinator base object.

            :param lscape: Landscape instance this coordinator belongs to.
        """
        super().__init__(lscape, *args, **kwargs)

        self._cl_upnp_hint_to_ip_lookup: Dict[str, str] = {}
        self._cl_ip_to_host_lookup: Dict[str, str] = {}
        return

    def activate(self, activation_params: LandscapeActivationParams):
        """
            Called by the :class:`LandscapeOperationalLayer` in order for the coordinator to be able to
            potentially enhanced devices.
        """
        return

    def attach_protocol_extensions(self, landscape: "Landscape", device_info: Dict[str, Any], device: LandscapeDevice):
        """
            Called when a landscape device is created in order to attach device extensions.
        """
        self.attach_extension_for_ssh(landscape, device_info, device)
        return

    def attach_extension_for_ssh(self, landscape: "Landscape", device_info: Dict[str, Any], device: LandscapeDevice):
        """
            Attaches an SSH agent extension to a landscape device if a
            corresponding credential and host are provided.

            :param landscape: The landscape the device belongs to.
            :param device_info: The configuration information for the device.
            :param device: The :class:`LandscapeDevice` being extended.
        """
        credentials = device.credentials

        ssh_cred = None
        for cred in credentials.values():
            if "ssh" in cred.categories:
                ssh_cred = cred
                break

        ssh_add_error = None
        
        if ssh_cred is not None:
            if "host" in device_info:
                host = device_info["host"]

                # The 'users' of the configuration names credentials, the SSH agent takes the
                # table of the credential objects.
                users = None
                if "users" in device_info:
                    users = resolve_user_credentials(landscape, device_info["users"])

                port = 22
                if "port" in device_info:
                    port = device_info["port"]

                pty_params = None
                if "pty_params" in device_info:
                    pty_params = device_info["pty_params"]

                self.create_ssh_agent(device, device_info, host, ssh_cred, 
                                      users=users, port=port, pty_params=pty_params)
            else:
                ssh_add_error = "missing 'host'"
        else:
            ssh_add_error = "missing 'ssh' credential"

        if self.MUST_INCLUDE_SSH and ssh_add_error is not None:
            type_name = type(self).__name__
            err_msg = f"{type_name} client needs to have an 'ssh' credential. ({ssh_add_error})"
            raise ConfigurationError(err_msg)

        return

    def configure_devices(self, landscape: "Landscape"):
        """
            Called by configuration tools running in the "Infrastructure Orchestration" layer to configure
            a coordinator devices.
        """
        raise AbstractMethodError("configure_devices: must be overloaded by specific coordinator classes that match the client platform.")


    def create_landscape_device(self, landscape: "Landscape", device_info: Dict[str, Any]) -> Tuple[FriendlyIdentifier, ClientBase]:
        """
            Called to declare a declared landscape device for a given coordinator.
        """
        host = device_info["host"]
        dev_type = device_info["deviceType"]
        fid = FriendlyIdentifier(host, host)

        device = self.CLIENT_TYPE(landscape, self, fid, dev_type, device_info)

        with self.begin_locked_coordinator_scope() as lkscope:
            self._cl_children[device.identity] = device

            # Register the ip address of the device so that 'lookup_device_by_ip' can find it
            ipaddr = device.ipaddr
            if ipaddr is not None:
                self._cl_ip_to_host_lookup[ipaddr] = device.identity

        self.attach_protocol_extensions(landscape, device_info, device)

        return fid, device

    def create_ssh_agent(self, device: LandscapeDevice, device_info: Dict[str, Any], host: str, cred: BaseCredential,
                         users: Optional[dict] = None, port: int = 22, pty_params: Optional[dict] = None):
        """
            Creates an SSH agent extension for the given device.  Derived
            coordinators should override this method if SSH support is
            mandatory.

            :param device: The device to attach the SSH agent to.
            :param device_info: Dictionary of configuration information for the device.
            :param host: Host name or IP address of the device.
            :param cred: Credential used for establishing the SSH connection.
            :param users: Optional dictionary of user account definitions.
            :param port: The SSH port number to connect on.
            :param pty_params: Optional PTY parameters for the session.
        """

        if self.MUST_INCLUDE_SSH:
            err_mgs = "if 'MUST_INCLUDE_SSH' is 'True' then 'create_ssh_agent' must be overloaded."
            raise AbstractMethodError(err_mgs)

        return

    def establish_connectivity(self, activation_params: LandscapeActivationParams):
        """
            Called by the :class:`LandscapeOperationalLayer` in order for the coordinator to be able to
            verify connectivity with devices.
        """
        results = []

        cmd: str = "echo 'It Works'"

        for dev in self.children:
            if dev.has_ssh_credential:
                agent = dev.ssh
                host = agent.host
                ipaddr = agent.ipaddr
                try:
                    status, stdout, stderr = agent.run_cmd(cmd)
                    results.append((host, ipaddr, status, stdout, stderr, None))
                except Exception as xcpt: # pylint: disable=broad-except
                    results.append((host, ipaddr, None, None, None, xcpt))

        return results

    def lookup_device_by_host(self, host: str) -> Union[LandscapeDevice, None]:
        """
            Looks up the agent for a device by its hostname.  If the
            agent is not found then the API returns None.

            :param host: The host name of the LandscapeDevice to search for.

            :returns: The found LandscapeDevice or None
        """
        device = None

        self._coord_lock.acquire()
        try:
            if host in self._cl_children:
                device = self._cl_children[host]
        finally:
            self._coord_lock.release()

        return device

    def lookup_device_by_ip(self, ip) -> Union[LandscapeDevice, None]:
        """
            Looks up the agent for a device by its ip address.  If the
            agent is not found then the API returns None.

            :param ip: The ip address of the LandscapeDevice to search for.

            :returns: The found LandscapeDevice or None
        """
        device = None

        self._coord_lock.acquire()
        try:
            if ip in self._cl_ip_to_host_lookup:
                host = self._cl_ip_to_host_lookup[ip]
                if host in self._cl_children:
                    device = self._cl_children[host]
        finally:
            self._coord_lock.release()

        return device

    def verify_connectivity(self, cmd: str = "echo 'It Works'", user: Optional[str] = None, raiseerror: bool = True) -> List[tuple]:
        """
            Loops through the nodes in the OSX client pool and utilizes the credentials for the specified user in order to verify
            connectivity with the remote node.

            :param cmd: A command to run on the remote machine in order
            to verify that osx connectivity can be establish.
            :param user: The name of the user credentials to use for connectivity.
            If the 'user' parameter is not provided, then the
            credentials of the default or priviledged user will be used.
            :param raiseerror: A boolean value indicating if this API should raise an Exception on failure.

            :returns: A list of errors encountered when verifying connectivity with the devices managed or watched by the coordinator.
        """
        results = []

        for agent in self.children_as_extension:
            host = agent.host
            ipaddr = agent.ipaddr
            try:
                status, stdout, stderr = agent.run_cmd(cmd)
                results.append((host, ipaddr, status, stdout, stderr, None))
            except Exception as xcpt: # pylint: disable=broad-except
                if raiseerror:
                    raise
                results.append((host, ipaddr, None, None, None, xcpt))

        return results

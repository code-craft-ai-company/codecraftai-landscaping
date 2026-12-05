"""
    .. module:: sshprotocolextension
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the sshprotocolextension functionality.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""
__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import Optional, Tuple, Union

import socket
import weakref

from ccai.errors.exceptions import ConfigurationError

from ccai.landscaping.extensions.protocol.protocolextension import ProtocolExtension

from ccai.credentials.sshcredential import SshCredential

from ccai.interop.aspects import AspectsCmd, DEFAULT_CMD_ASPECTS
from ccai.interop.protocols.ssh.sshagent import SshAgent
from ccai.interop.protocols.ssh.sshconst import SshJumpParams

# The optional items of a device or service configuration that control the checking of the
# SSH host key of the device.  The same items in the 'apod.environment' section of the landscape
# are the landscape-wide defaults, an item on a device or service overrides the default.
CONFIG_KEY_VERIFY_HOST_KEYS = "verify_host_keys"
CONFIG_KEY_KNOWN_HOSTS_PATH = "known_hosts_path"


def get_host_key_options(config_info: dict, landscape_defaults: Optional[dict] = None) -> Tuple[bool, Optional[str]]:
    """
        Gets the SSH host key checking options for a device or service.  The host key of a device is
        checked unless it is opted out of with ``verify_host_keys: false``, which is meant for the
        ephemeral hosts of a lab whose keys are not in a known_hosts file.  Each item is looked up on
        the configuration of the device or service first, then in the landscape-wide defaults (the
        'apod.environment' section, see :meth:`LandscapeConfigurationLayer.get_host_key_defaults`).

        :param config_info: The configuration information dictionary from the landscape file for the host.
        :param landscape_defaults: The landscape-wide defaults, a dictionary that may have the
                                   'verify_host_keys' and 'known_hosts_path' items.

        :returns: A tuple of the 'verify_host_keys' flag, ``True`` when neither the configuration nor the
                  defaults have the item, and the 'known_hosts_path', ``None`` when neither has the item.

        :raises ConfigurationError: When 'verify_host_keys' is not a boolean or 'known_hosts_path' is not a string.
    """
    if landscape_defaults is None:
        landscape_defaults = {}

    verify_host_keys = True
    verify_source = None
    if CONFIG_KEY_VERIFY_HOST_KEYS in config_info:
        verify_host_keys = config_info[CONFIG_KEY_VERIFY_HOST_KEYS]
        verify_source = "device or service configuration"
    elif CONFIG_KEY_VERIFY_HOST_KEYS in landscape_defaults:
        verify_host_keys = landscape_defaults[CONFIG_KEY_VERIFY_HOST_KEYS]
        verify_source = "'apod.environment' section of the landscape"

    if verify_source is not None and not isinstance(verify_host_keys, bool):
        errmsg = "The '{}' item of the {} must be 'true' or 'false'. value={}".format(
            CONFIG_KEY_VERIFY_HOST_KEYS, verify_source, repr(verify_host_keys))
        raise ConfigurationError(errmsg)

    known_hosts_path = None
    known_hosts_source = None
    if CONFIG_KEY_KNOWN_HOSTS_PATH in config_info:
        known_hosts_path = config_info[CONFIG_KEY_KNOWN_HOSTS_PATH]
        known_hosts_source = "device or service configuration"
    elif CONFIG_KEY_KNOWN_HOSTS_PATH in landscape_defaults:
        known_hosts_path = landscape_defaults[CONFIG_KEY_KNOWN_HOSTS_PATH]
        known_hosts_source = "'apod.environment' section of the landscape"

    if known_hosts_source is not None and known_hosts_path is not None and not isinstance(known_hosts_path, str):
        errmsg = "The '{}' item of the {} must be the path of a known_hosts file. value={}".format(
            CONFIG_KEY_KNOWN_HOSTS_PATH, known_hosts_source, repr(known_hosts_path))
        raise ConfigurationError(errmsg)

    return verify_host_keys, known_hosts_path


class SshProtocolExtension(SshAgent, ProtocolExtension):
    """
        SSH agent integrated as a protocol extension for a landscape device.
    """

    def __init__(self, host: str, primary_credential: SshCredential, users: Optional[dict] = None, port: int = 22,
                 jump: Union[str, SshJumpParams, None] = None, pty_params: Optional[dict] = None, called_id: Optional[str]=None,
                 look_for_keys: bool = False, verify_host_keys: bool = True, known_hosts_path: Optional[str] = None,
                 aspects: AspectsCmd = DEFAULT_CMD_ASPECTS):
        """
            Constructs an :class:`SshProtocolExtension` instance.

            :param host: Host name or IP address for the SSH connection.
            :param primary_credential: Primary credential used for authentication.
            :param users: Optional dictionary of additional users.
            :param port: SSH port to connect to.
            :param jump: Jump host or parameters.
            :param pty_params: Optional PTY parameters.
            :param called_id: Identifier used when logging sessions.
            :param look_for_keys: Indicates if agent keys should be used.
            :param verify_host_keys: If ``True`` (default) unknown host keys are rejected; pass ``False``
                                     to accept them for ephemeral lab devices (no MITM protection).
            :param known_hosts_path: Optional known_hosts file loaded in addition to the system one.
            :param aspects: Command aspects controlling execution behavior.
        """
        try:
            SshAgent.__init__(self, host, primary_credential, users=users, port=port, jump=jump, pty_params=pty_params,
                              called_id=called_id, look_for_keys=look_for_keys, verify_host_keys=verify_host_keys,
                              known_hosts_path=known_hosts_path, aspects=aspects)
        except (socket.gaierror, OSError) as exc:
            errmsg = f"Error initializing SshProtocolExtension for host={host}: {exc}"
            raise ConfigurationError(errmsg) from exc

        ProtocolExtension.__init__(self)
        return
    
    def initialize(self, coord_ref: weakref.ReferenceType, basedevice_ref: weakref.ReferenceType, extid: str, location: str, configinfo: dict, **kwargs):
        """
            Initializes the landscape device extension. It is not required to call this function in order to use an SSHAgent, it is used
            when an agent is attached to a LandscapeDevice as a device extension.

            :param coord_ref: A weak reference to the coordinator that is managing interactions through this
            device extension.
            :param extid: A unique reference that can be used to identify this device via the coordinator even if its location changes.
            :param location: The location reference where this device can be found via the coordinator.
            :param configinfo: The configuration information dictionary from the landscape file for the specified host.
            :param kwargs: Protocol-specific extra initialization data forwarded to :class:`ProtocolExtension`.
        """
        ProtocolExtension.initialize(self, coord_ref, basedevice_ref, extid, location, configinfo, **kwargs)
        return

"""
    Regression tests for how the client, node and service coordinators register the
    devices that they create and attach the SSH extension to them.

    The coordinators are built with ``object.__new__`` and only the attributes that
    the methods under test touch are seeded.  No SSH connection is made, the SSH
    extension is replaced by a recording stand-in where one would be created.

      * ``lookup_device_by_host`` and ``lookup_device_by_ip`` find the devices that
        ``create_landscape_device`` registered;
      * the ``users`` of a configuration are resolved to credential objects before
        they are handed to the SSH extension;
      * the Windows client and Raspberry Pi node coordinators attach an initialized
        :class:`SshProtocolExtension` that honors the ``jump`` configuration;
      * the host key checking options of a configuration, and the landscape-wide
        defaults of the ``apod.environment`` section, are carried through to the
        SSH extension, an option on the device overriding the default;
      * the Raspberry Pi node coupling creates a :class:`PiNodeCoordinator`.
"""

from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

import threading

from ccai.testbase import verification

from ccai.errors.exceptions import ConfigurationError

from ccai.interop.protocols.ssh.sshagent import SshAgent

import ccai.landscaping.clients.windows.windowsclientcoordinator as windowsclientcoordinator_module
import ccai.landscaping.clusters.raspberrypi.pinodecoordinator as pinodecoordinator_module

from ccai.landscaping.clients.clientcoordinatorbase import ClientCoordinatorBase
from ccai.landscaping.clients.windows.windowsclientcoordinator import WindowsClientCoordinator
from ccai.landscaping.clusters.nodecoordinatorbase import NodeCoordinatorBase
from ccai.landscaping.clusters.raspberrypi.pinodecoordinator import PiNodeCoordinator
from ccai.landscaping.clusters.raspberrypi.pinodecoordinatorcoupling import PiNodeCoordinatorCoupling
from ccai.landscaping.coordinatorbase import resolve_user_credentials
from ccai.landscaping.extensions.protocol.sshprotocolextension import SshProtocolExtension, get_host_key_options
from ccai.landscaping.services.servicecoordinatorbase import ServiceCoordinatorBase


class _FakeCredential:
    """
        A stand-in for a credential, that only has the categories that the coordinators look at.
    """

    def __init__(self, identifier: str, categories: List[str]) -> None:
        """
            Records the identifier and the categories of the credential.

            :param identifier: The identifier of the credential.
            :param categories: The categories of the credential.
        """
        self.identifier = identifier
        self.categories = categories
        return


class _FakeDevice:
    """
        A stand-in for the client, node or service that a coordinator creates.
    """

    def __init__(self, landscape: Any, coordinator: Any, friendly_id: Any, item_type: str, item_info: dict) -> None:
        """
            Creates the stand-in with the constructor signature of the landscape devices and services.

            :param landscape: The landscape that the item belongs to.
            :param coordinator: The coordinator that created the item.
            :param friendly_id: The friendly identifier of the item.
            :param item_type: The declared type of the item.
            :param item_info: The configuration of the item.
        """
        # The coordinator is kept referenced, the extensions only hold a weak reference to it
        self.coordinator = coordinator
        self.identity = friendly_id.identity
        self.host = item_info["host"]
        self.ipaddr = item_info.get("ipaddr", None)
        self.credentials = {}
        if "ssh_credential" in item_info:
            self.credentials["ssh"] = item_info["ssh_credential"]
        self.attached_extensions = {}
        return

    def attach_extension(self, ext_type: str, extension: Any) -> None:
        """
            Records the extension that was attached.

            :param ext_type: The type that the extension is attached as.
            :param extension: The extension that is attached.
        """
        self.attached_extensions[ext_type] = extension
        return


class _RecordingSshExtension:
    """
        A stand-in for the :class:`SshProtocolExtension`, that records how it was created and initialized.
    """

    def __init__(self, host: str, primary_credential: Any, **kwargs) -> None:
        """
            Records the arguments that the extension was created with.

            :param host: The host of the SSH connection.
            :param primary_credential: The primary credential of the SSH connection.
            :param kwargs: The keyword arguments that the extension was created with.
        """
        self.host = host
        self.primary_credential = primary_credential
        self.kwargs = kwargs
        self.initialize_args = None
        return

    def initialize(self, *args, **kwargs) -> None:
        """
            Records the arguments that the extension was initialized with.

            :param args: The positional arguments of the initialization.
            :param kwargs: The keyword arguments of the initialization.
        """
        self.initialize_args = args
        return


def _build_coordinator(coordinator_type: type, item_type_attr: str) -> Any:
    """
        Builds a minimally-initialised coordinator, of a private sub-class of the coordinator type
        given, that creates :class:`_FakeDevice` items and records the calls to ``create_ssh_agent``.

        :param coordinator_type: The coordinator type to build.
        :param item_type_attr: The name of the class attribute that has the type of the items that
                               the coordinator creates, 'CLIENT_TYPE' or 'SERVICE_TYPE'.

        :returns: A test-ready coordinator instance, that has a 'ssh_agent_calls' list.
    """

    class _RecordingCoordinator(coordinator_type):
        """
            A coordinator that records the calls to ``create_ssh_agent``.
        """

        def create_ssh_agent(self, device, device_info, host, cred, users=None, port=22, pty_params=None):
            """
                Records the arguments that the SSH agent would be created with.
            """
            self.ssh_agent_calls.append({"host": host, "cred": cred, "users": users, "port": port, "pty_params": pty_params})
            return

    setattr(_RecordingCoordinator, item_type_attr, _FakeDevice)

    coordinator = object.__new__(_RecordingCoordinator)

    coordinator._coord_lock = threading.RLock()
    coordinator._cl_children = {}
    coordinator._cl_upnp_hint_to_ip_lookup = {}
    coordinator._cl_ip_to_host_lookup = {}
    coordinator.ssh_agent_calls = []

    return coordinator


def _build_landscape(credentials: Dict[str, Any], host_key_defaults: Optional[dict] = None) -> MagicMock:
    """
        Builds a mock landscape whose credential manager looks credentials up in the table given.

        :param credentials: The table of credentials by name.
        :param host_key_defaults: The landscape-wide SSH host key defaults that the configuration layer
                                  returns, none when not given.

        :returns: A ``MagicMock`` standing in for a Landscape object.
    """

    def _lookup_credential(credkey: str) -> Any:
        return credentials[credkey]

    def _lookup_multiple_credentials(credential_keys: List[str]) -> Dict[str, Any]:
        cred_table = {}
        for credkey in credential_keys:
            cred_table[credkey] = credentials[credkey]
        return cred_table

    lscape = MagicMock()
    lscape.credential_manager.lookup_credential.side_effect = _lookup_credential
    lscape.credential_manager.lookup_multiple_credentials.side_effect = _lookup_multiple_credentials

    if host_key_defaults is None:
        host_key_defaults = {}
    lscape.layer_configuration.get_host_key_defaults.return_value = host_key_defaults

    return lscape


# ---------------------------------------------------------------------------
# lookup_device_by_host() and lookup_device_by_ip()
# ---------------------------------------------------------------------------


def test_client_coordinator_finds_a_created_device_by_host_and_by_ip() -> None:
    coordinator = _build_coordinator(ClientCoordinatorBase, "CLIENT_TYPE")
    lscape = _build_landscape({})

    device_info = {"host": "client-1", "ipaddr": "10.0.0.5", "deviceType": "network/client-linux"}
    _, device = coordinator.create_landscape_device(lscape, device_info)

    verification.assert_true(coordinator.lookup_device_by_host("client-1") is device)
    verification.assert_true(coordinator.lookup_device_by_ip("10.0.0.5") is device)
    verification.assert_equal(coordinator.lookup_device_by_host("client-2"), None)
    verification.assert_equal(coordinator.lookup_device_by_ip("10.0.0.6"), None)
    return


def test_node_coordinator_finds_a_created_device_by_host_and_by_ip() -> None:
    coordinator = _build_coordinator(NodeCoordinatorBase, "CLIENT_TYPE")
    lscape = _build_landscape({})

    device_info = {"host": "node-1", "ipaddr": "10.0.1.5", "deviceType": "network/raspberrypi-node"}
    _, device = coordinator.create_landscape_device(lscape, device_info)

    verification.assert_true(coordinator.lookup_device_by_host("node-1") is device)
    verification.assert_true(coordinator.lookup_device_by_ip("10.0.1.5") is device)
    verification.assert_equal(coordinator.lookup_device_by_host("node-2"), None)
    verification.assert_equal(coordinator.lookup_device_by_ip("10.0.1.6"), None)
    return


# ---------------------------------------------------------------------------
# The 'users' of a configuration are resolved to credentials
# ---------------------------------------------------------------------------


def test_resolve_user_credentials_with_a_list_of_credential_names() -> None:
    cred_admin = _FakeCredential("admin-user", ["ssh"])
    cred_guest = _FakeCredential("guest-user", ["ssh"])
    lscape = _build_landscape({"admin-user": cred_admin, "guest-user": cred_guest})

    users = resolve_user_credentials(lscape, ["admin-user", "guest-user"])

    verification.assert_equal(sorted(users.keys()), ["admin-user", "guest-user"])
    verification.assert_true(users["admin-user"] is cred_admin)
    verification.assert_true(users["guest-user"] is cred_guest)
    return


def test_resolve_user_credentials_with_a_mapping_of_role_to_credential_name() -> None:
    cred_admin = _FakeCredential("admin-user", ["ssh"])
    lscape = _build_landscape({"admin-user": cred_admin})

    users = resolve_user_credentials(lscape, {"admin": "admin-user"})

    verification.assert_equal(list(users.keys()), ["admin"])
    verification.assert_true(users["admin"] is cred_admin)
    return


def test_resolve_user_credentials_without_users_is_none() -> None:
    lscape = _build_landscape({})

    users = resolve_user_credentials(lscape, None)

    verification.assert_equal(users, None)
    return


def test_resolve_user_credentials_rejects_a_users_item_that_is_not_a_list_or_mapping() -> None:
    lscape = _build_landscape({})

    raised = None
    try:
        resolve_user_credentials(lscape, "admin-user")
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    return


def test_client_and_node_coordinators_hand_credentials_to_the_ssh_agent() -> None:
    cred_primary = _FakeCredential("primary", ["ssh"])
    cred_admin = _FakeCredential("admin-user", ["ssh"])

    for coordinator_type in [ClientCoordinatorBase, NodeCoordinatorBase]:
        coordinator = _build_coordinator(coordinator_type, "CLIENT_TYPE")
        lscape = _build_landscape({"admin-user": cred_admin})

        device_info = {
            "host": "host-1", "ipaddr": "10.0.0.5", "deviceType": "network/any",
            "ssh_credential": cred_primary, "users": ["admin-user"]
        }
        coordinator.create_landscape_device(lscape, device_info)

        verification.assert_equal(len(coordinator.ssh_agent_calls), 1)

        users = coordinator.ssh_agent_calls[0]["users"]
        verification.assert_equal(list(users.keys()), ["admin-user"])
        verification.assert_true(users["admin-user"] is cred_admin)
        verification.assert_true(coordinator.ssh_agent_calls[0]["cred"] is cred_primary)
    return


def test_service_coordinator_hands_credentials_to_the_ssh_agent() -> None:
    cred_primary = _FakeCredential("primary", ["ssh"])
    cred_admin = _FakeCredential("admin-user", ["ssh"])

    coordinator = _build_coordinator(ServiceCoordinatorBase, "SERVICE_TYPE")
    lscape = _build_landscape({"admin-user": cred_admin})

    service_info = {
        "host": "svc-1", "ipaddr": "10.0.2.5", "serviceType": "service/any",
        "ssh_credential": cred_primary, "users": {"admin": "admin-user"}
    }
    coordinator.create_landscape_service(lscape, service_info)

    verification.assert_equal(len(coordinator.ssh_agent_calls), 1)

    users = coordinator.ssh_agent_calls[0]["users"]
    verification.assert_equal(list(users.keys()), ["admin"])
    verification.assert_true(users["admin"] is cred_admin)
    return


def test_a_configuration_without_users_hands_none_to_the_ssh_agent() -> None:
    cred_primary = _FakeCredential("primary", ["ssh"])

    coordinator = _build_coordinator(ClientCoordinatorBase, "CLIENT_TYPE")
    lscape = _build_landscape({})

    device_info = {"host": "host-1", "ipaddr": "10.0.0.5", "deviceType": "network/any", "ssh_credential": cred_primary}
    coordinator.create_landscape_device(lscape, device_info)

    verification.assert_equal(len(coordinator.ssh_agent_calls), 1)
    verification.assert_equal(coordinator.ssh_agent_calls[0]["users"], None)
    return


# ---------------------------------------------------------------------------
# The Windows client and Raspberry Pi node coordinators attach an SSH protocol extension
# ---------------------------------------------------------------------------


def _create_ssh_agent_with_recording_extension(coordinator_module: Any, coordinator_type: type, device_info: dict,
                                               host_key_defaults: Optional[dict] = None) -> Any:
    """
        Calls ``create_ssh_agent`` of a coordinator, with the :class:`SshProtocolExtension` of its module
        replaced by the recording stand-in, and returns the device that the extension was attached to.

        :param coordinator_module: The module of the coordinator.
        :param coordinator_type: The coordinator type to call.
        :param device_info: The configuration of the device.
        :param host_key_defaults: The landscape-wide SSH host key defaults, none when not given.

        :returns: The :class:`_FakeDevice` that the coordinator attached the extension to.
    """
    coordinator = object.__new__(coordinator_type)
    lscape = _build_landscape({}, host_key_defaults=host_key_defaults)
    coordinator._lscape_ref = lambda: lscape
    cred = _FakeCredential("primary", ["ssh"])

    fid = MagicMock()
    fid.identity = device_info["host"]
    device = _FakeDevice(lscape, coordinator, fid, "network/any", device_info)

    original_extension_type = coordinator_module.SshProtocolExtension
    coordinator_module.SshProtocolExtension = _RecordingSshExtension
    try:
        coordinator.create_ssh_agent(device, device_info, device_info["host"], cred, users=None, port=2222, pty_params=None)
    finally:
        coordinator_module.SshProtocolExtension = original_extension_type

    return device


def test_windows_and_pi_coordinators_attach_an_initialized_extension_that_has_the_jump() -> None:
    coordinator_cases = [
        (windowsclientcoordinator_module, WindowsClientCoordinator),
        (pinodecoordinator_module, PiNodeCoordinator)
    ]

    for coordinator_module, coordinator_type in coordinator_cases:
        device_info = {"host": "host-1", "jump": "jump-host"}

        device = _create_ssh_agent_with_recording_extension(coordinator_module, coordinator_type, device_info)

        verification.assert_equal(list(device.attached_extensions.keys()), ["network/ssh"])

        ssh_ext = device.attached_extensions["network/ssh"]
        verification.assert_true(isinstance(ssh_ext, _RecordingSshExtension))
        verification.assert_equal(ssh_ext.host, "host-1")
        verification.assert_equal(ssh_ext.kwargs["jump"], "jump-host")
        verification.assert_equal(ssh_ext.kwargs["port"], 2222)

        # The extension is initialized with the coordinator, the device, and the configuration
        verification.assert_true(ssh_ext.initialize_args is not None)
        coord_ref, device_ref, extid, location, configinfo = ssh_ext.initialize_args
        verification.assert_true(isinstance(coord_ref(), coordinator_type))
        verification.assert_true(device_ref() is device)
        verification.assert_equal(extid, "host-1")
        verification.assert_equal(location, "host-1")
        verification.assert_true(configinfo is device_info)
    return


def test_coordinators_check_host_keys_unless_the_configuration_opts_out() -> None:
    coordinator_cases = [
        (windowsclientcoordinator_module, WindowsClientCoordinator),
        (pinodecoordinator_module, PiNodeCoordinator)
    ]

    for coordinator_module, coordinator_type in coordinator_cases:
        default_device = _create_ssh_agent_with_recording_extension(coordinator_module, coordinator_type, {"host": "host-1"})
        default_ext = default_device.attached_extensions["network/ssh"]
        verification.assert_equal(default_ext.kwargs["verify_host_keys"], True)
        verification.assert_equal(default_ext.kwargs["known_hosts_path"], None)

        lab_info = {"host": "host-2", "verify_host_keys": False}
        lab_device = _create_ssh_agent_with_recording_extension(coordinator_module, coordinator_type, lab_info)
        lab_ext = lab_device.attached_extensions["network/ssh"]
        verification.assert_equal(lab_ext.kwargs["verify_host_keys"], False)
    return


def test_coordinators_apply_the_landscape_wide_host_key_default() -> None:
    coordinator_cases = [
        (windowsclientcoordinator_module, WindowsClientCoordinator),
        (pinodecoordinator_module, PiNodeCoordinator)
    ]

    lab_defaults = {"verify_host_keys": False, "known_hosts_path": "/lab/known_hosts"}

    for coordinator_module, coordinator_type in coordinator_cases:
        # A device without host key items takes the landscape-wide defaults
        default_device = _create_ssh_agent_with_recording_extension(
            coordinator_module, coordinator_type, {"host": "host-1"}, host_key_defaults=lab_defaults)
        default_ext = default_device.attached_extensions["network/ssh"]
        verification.assert_equal(default_ext.kwargs["verify_host_keys"], False)
        verification.assert_equal(default_ext.kwargs["known_hosts_path"], "/lab/known_hosts")

        # An item on the device overrides the landscape-wide default
        strict_info = {"host": "host-2", "verify_host_keys": True}
        strict_device = _create_ssh_agent_with_recording_extension(
            coordinator_module, coordinator_type, strict_info, host_key_defaults=lab_defaults)
        strict_ext = strict_device.attached_extensions["network/ssh"]
        verification.assert_equal(strict_ext.kwargs["verify_host_keys"], True)
        verification.assert_equal(strict_ext.kwargs["known_hosts_path"], "/lab/known_hosts")
    return


# ---------------------------------------------------------------------------
# The host key checking options
# ---------------------------------------------------------------------------


def test_host_key_options_default_to_checking_the_host_key() -> None:
    verify_host_keys, known_hosts_path = get_host_key_options({"host": "host-1"})

    verification.assert_equal(verify_host_keys, True)
    verification.assert_equal(known_hosts_path, None)
    return


def test_host_key_options_are_read_from_the_configuration() -> None:
    config_info = {"host": "host-1", "verify_host_keys": False, "known_hosts_path": "~/lab/known_hosts"}

    verify_host_keys, known_hosts_path = get_host_key_options(config_info)

    verification.assert_equal(verify_host_keys, False)
    verification.assert_equal(known_hosts_path, "~/lab/known_hosts")
    return


def test_host_key_options_reject_a_verify_host_keys_that_is_not_a_boolean() -> None:
    raised = None
    try:
        get_host_key_options({"host": "host-1", "verify_host_keys": "no"})
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    return


def test_host_key_options_fall_back_to_the_landscape_wide_defaults() -> None:
    landscape_defaults = {"verify_host_keys": False, "known_hosts_path": "/lab/known_hosts"}

    verify_host_keys, known_hosts_path = get_host_key_options({"host": "host-1"}, landscape_defaults)

    verification.assert_equal(verify_host_keys, False)
    verification.assert_equal(known_hosts_path, "/lab/known_hosts")
    return


def test_host_key_options_of_the_device_override_the_landscape_wide_defaults() -> None:
    landscape_defaults = {"verify_host_keys": False, "known_hosts_path": "/lab/known_hosts"}
    config_info = {"host": "host-1", "verify_host_keys": True, "known_hosts_path": "/device/known_hosts"}

    verify_host_keys, known_hosts_path = get_host_key_options(config_info, landscape_defaults)

    verification.assert_equal(verify_host_keys, True)
    verification.assert_equal(known_hosts_path, "/device/known_hosts")
    return


def test_host_key_options_reject_a_landscape_wide_default_that_is_not_a_boolean() -> None:
    raised = None
    try:
        get_host_key_options({"host": "host-1"}, {"verify_host_keys": "no"})
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("apod.environment" in str(raised))
    return


def test_ssh_protocol_extension_forwards_the_host_key_options_to_the_ssh_agent() -> None:
    cred = _FakeCredential("primary", ["ssh"])

    recorded_kwargs = {}

    def _recording_init(self, host, primary_credential, **kwargs):
        recorded_kwargs.update(kwargs)
        return

    original_init = SshAgent.__init__
    SshAgent.__init__ = _recording_init
    try:
        SshProtocolExtension("host-1", cred, verify_host_keys=False, known_hosts_path="/lab/known_hosts")
    finally:
        SshAgent.__init__ = original_init

    verification.assert_equal(recorded_kwargs["verify_host_keys"], False)
    verification.assert_equal(recorded_kwargs["known_hosts_path"], "/lab/known_hosts")
    return


# ---------------------------------------------------------------------------
# The Raspberry Pi node coupling
# ---------------------------------------------------------------------------


def test_pi_node_coupling_creates_the_pi_node_coordinator() -> None:
    verification.assert_true(PiNodeCoordinatorCoupling.COORDINATOR_TYPE is PiNodeCoordinator)
    return


def test_ssh_protocol_extension_passes_run_cmd_stdin_through() -> None:
    # The landscape's SSH extension does not override run_cmd or open_session, so the keyword-only
    # 'stdin' of interop's SshAgent.run_cmd (and of the sessions it opens) reaches the exec channel.
    import inspect

    from ccai.landscaping.extensions.protocol.sshprotocolextension import SshProtocolExtension

    verification.assert_true(SshProtocolExtension.run_cmd is SshAgent.run_cmd)
    verification.assert_true(SshProtocolExtension.open_session is SshAgent.open_session)

    stdin_param = inspect.signature(SshProtocolExtension.run_cmd).parameters["stdin"]
    verification.assert_equal(stdin_param.kind, inspect.Parameter.KEYWORD_ONLY)
    verification.assert_equal(stdin_param.default, None)
    return

"""
    Regression tests for how the :class:`VSphereService` creates its vSphere client.

    The ``vsphereservice`` module imports the ``ccai.landscaping.landscape`` module, which
    reads the application singleton when the :class:`Landscape` class is defined.
    ``_import_vsphereservice_module`` imports it as it is when an application persona
    exists, and with a stand-in for the application singleton when it does not.

    No vCenter is contacted.  The client type of the module is replaced by a recording
    stand-in, so the tests see exactly how the service calls the client constructor.

      * the client is created with keyword arguments, its constructor is keyword-only;
      * the credential that is handed to the client is a :class:`BasicCredential`;
      * a service that has no basic credential is a configuration error;
      * the ``verify_certificate`` item of the service configuration is carried through.
"""

from typing import Any, Dict, Optional
from unittest.mock import MagicMock

from ccai.testbase import verification

from ccai.errors.exceptions import ConfigurationError, SemanticError

from ccai.credentials.basiccredential import BasicCredential

from ccai.landscaping.friendlyidentifier import FriendlyIdentifier


class _RecordingVSphereClient:
    """
        A stand-in for the vSphere client, whose constructor is keyword-only like the constructor
        of the real client, and records the arguments that it was called with.
    """

    def __init__(self, *, host: str, credential: Any, port: Optional[int] = None, scheme: str = "https",
                 headers: Optional[Dict[str, str]] = None, verify_certificate: Optional[bool] = None,
                 aspects: Any = None) -> None:
        """
            Records the arguments that the client was created with.

            :param host: Hostname or IP of the vCenter server.
            :param credential: The credential of the client.
            :param port: Optional non-default port.
            :param scheme: URL scheme.
            :param headers: Optional default headers.
            :param verify_certificate: Override of the TLS verification.
            :param aspects: The default aspects of the client.
        """
        self.host = host
        self.credential = credential
        self.verify_certificate = verify_certificate
        return


class _NotABasicCredential:
    """
        A stand-in for a credential that has no username and password, such as a token credential.
    """

    categories = ["api-token"]


def _import_vsphereservice_module() -> Any:
    """
        Imports the ``vsphereservice`` module.  When no application persona has been established,
        the import is repeated with a stand-in for the application singleton, which the class body
        of the :class:`Landscape` reads.

        :returns: The ``ccai.landscaping.services.vmware.vsphere.vsphereservice`` module.
    """
    vsphereservice_module = None

    try:
        import ccai.landscaping.services.vmware.vsphere.vsphereservice as vsphereservice_module
    except SemanticError:
        import ccai.thisapp.wellknown as thisapp_wellknown

        original_singleton = thisapp_wellknown.ThisApplicationSingleton
        thisapp_wellknown.ThisApplicationSingleton = MagicMock()
        try:
            import ccai.landscaping.services.vmware.vsphere.vsphereservice as vsphereservice_module
        finally:
            thisapp_wellknown.ThisApplicationSingleton = original_singleton

    return vsphereservice_module


def _create_service(credentials: Dict[str, Any], extra_config: Optional[dict] = None) -> Any:
    """
        Creates a :class:`VSphereService` whose client type is the recording stand-in.

        :param credentials: The table of the credentials that the credential manager of the landscape
                            has.  The service references all of them, in the order of the table.
        :param extra_config: Additional items for the service configuration.

        :returns: The :class:`VSphereService` that was created.
    """
    vsphereservice_module = _import_vsphereservice_module()

    def _lookup_credential(credkey: str) -> Any:
        return credentials[credkey]

    lscape = MagicMock()
    lscape.credential_manager.lookup_credential.side_effect = _lookup_credential

    coordinator = MagicMock()

    # The 'ipaddr' is declared so that the host name does not have to resolve
    service_config = {
        "name": "vcenter-lab",
        "host": "vcenter.lab.example",
        "ipaddr": "127.0.0.1",
        "serviceType": "service/vsphere",
        "credentials": list(credentials.keys())
    }
    if extra_config is not None:
        service_config.update(extra_config)

    fid = FriendlyIdentifier(service_config["host"], service_config["host"])

    original_agent_type = vsphereservice_module.VSphereAgent
    vsphereservice_module.VSphereAgent = _RecordingVSphereClient
    try:
        service = vsphereservice_module.VSphereService(lscape, coordinator, fid, "service/vsphere", service_config)
    finally:
        vsphereservice_module.VSphereAgent = original_agent_type

    return service


def _build_basic_credential(identifier: str = "vcenter-admin") -> BasicCredential:
    """
        Builds a basic credential for the vCenter server.

        :param identifier: The identifier of the credential.

        :returns: A :class:`BasicCredential` instance.
    """
    credential = BasicCredential(identifier=identifier, categories=["basic"], username="administrator", password="not-a-secret")
    return credential


def test_the_vsphere_client_is_created_with_keyword_arguments() -> None:
    credential = _build_basic_credential()

    service = _create_service({"vcenter-admin": credential})

    vsagent = service.vsagent
    verification.assert_true(isinstance(vsagent, _RecordingVSphereClient))
    verification.assert_equal(vsagent.host, "vcenter.lab.example")
    verification.assert_true(vsagent.credential is credential)

    # Without a 'verify_certificate' item the client keeps its own default, which verifies
    verification.assert_equal(vsagent.verify_certificate, None)
    return


def test_the_basic_credential_is_picked_from_the_credentials_of_the_service() -> None:
    credential = _build_basic_credential()

    # The credential that the client cannot use is first in the table
    service = _create_service({"vcenter-token": _NotABasicCredential(), "vcenter-admin": credential})

    verification.assert_true(service.vsagent.credential is credential)
    return


def test_a_service_without_a_basic_credential_is_a_configuration_error() -> None:
    raised = None
    try:
        _create_service({"vcenter-token": _NotABasicCredential()})
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("vcenter-lab" in str(raised))
    return


def test_verify_certificate_is_carried_through_from_the_service_configuration() -> None:
    credential = _build_basic_credential()

    service = _create_service({"vcenter-admin": credential}, extra_config={"verify_certificate": False})

    verification.assert_equal(service.vsagent.verify_certificate, False)
    return


def test_a_verify_certificate_that_is_not_a_boolean_is_a_configuration_error() -> None:
    credential = _build_basic_credential()

    raised = None
    try:
        _create_service({"vcenter-admin": credential}, extra_config={"verify_certificate": "no"})
    except ConfigurationError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    return

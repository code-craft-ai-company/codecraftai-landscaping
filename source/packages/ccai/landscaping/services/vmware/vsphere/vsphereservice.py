"""
    .. module:: vsphereservice
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the vsphereservice functionality.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""
__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []

import os

from typing import TYPE_CHECKING

from ccai.credentials.basiccredential import BasicCredential

from ccai.errors.exceptions import ConfigurationError

from ccai.landscaping.coordinatorbase import CoordinatorBase
from ccai.landscaping.friendlyidentifier import FriendlyIdentifier
from ccai.landscaping.landscape import Landscape
from ccai.landscaping.services.servicebase import ServiceBase

from ccai.landscaping.services.vmware.vsphere.vsphereagent import VSphereAgent

if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape
    from ccai.landscaping.coordinatorbase import CoordinatorBase

class VSphereService(ServiceBase):
    """
        Service wrapper used to manage vSphere interactions.
    """

    def __init__(self, lscape: Landscape, coordinator: CoordinatorBase, friendly_id:
                 FriendlyIdentifier, service_type: str, service_config: dict):
        """
            Initializes a :class:`VSphereService` instance.

            :param lscape: Owning landscape instance.
            :param coordinator: Coordinator that created the service.
            :param friendly_id: Friendly identifier for the service.
            :param service_type: String indicating the service type.
            :param service_config: Configuration dictionary for the service.
        """
        super().__init__(lscape, coordinator, friendly_id, service_type, service_config)
        
        credmgr = lscape.credential_manager

        self._credential_table = {}
        if "credentials" in service_config:
            for cred_name in service_config["credentials"]:
                self._credential_table[cred_name] = credmgr.lookup_credential(cred_name)
        
        # The vSphere client authenticates with a username and password, so the credential
        # that is handed to it must be a 'BasicCredential'.
        self._credential = None
        for cred in self._credentials.values():
            if isinstance(cred, BasicCredential):
                self._credential = cred
                break

        if self._credential is None:
            errmsg_lines = [
                "A vSphere service must reference a 'basic' credential, that has a username and password.",
                "SERVICE: {}".format(service_config.get("name", self.host)),
                "CREDENTIALS: {}".format(", ".join([str(ckey) for ckey in self._credentials.keys()]))
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise ConfigurationError(errmsg)

        # 'verify_certificate' is optional.  When it is not in the service configuration, the
        # default of the client is used, which verifies the certificate of the vCenter server.
        # A lab vCenter with a self-signed certificate is declared with 'verify_certificate: false'.
        verify_certificate = service_config.get("verify_certificate", None)
        if verify_certificate is not None and not isinstance(verify_certificate, bool):
            errmsg_lines = [
                "The 'verify_certificate' item of a vSphere service must be 'true' or 'false'.",
                "SERVICE: {}".format(service_config.get("name", self.host)),
                "VALUE: {}".format(repr(verify_certificate))
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise ConfigurationError(errmsg)

        # The constructor of the client only takes keyword arguments
        self._vsagent = VSphereAgent(host=self.host, credential=self._credential, verify_certificate=verify_certificate)
        return
    
    @property
    def vsagent(self):
        """
            Returns the :class:`VSphereAgent` associated with this service.

            :returns: VSphereAgent instance.
        """
        return self._vsagent

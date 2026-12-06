"""
    .. module:: linuxclient
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Contains the LinuxClient object.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import TYPE_CHECKING

from ccai.credentials.basiccredential import BasicCredential
from ccai.errors.exceptions import CommandError
from ccai.interop.interfaces.isystemcontext import ISystemContext
from ccai.interop.protocols.ssh.sshsession import SshSession
from ccai.landscaping.friendlyidentifier import FriendlyIdentifier
from ccai.landscaping.clients.clientbase import ClientBase

from ccai.landscaping.clients.linux.ext.commandsext import CommandsExt
from ccai.landscaping.clients.linux.ext.configureext import ConfigureExt

from ccai.interop.protocols.ssh.sshagent import SshAgent


if TYPE_CHECKING:
    from ccai.landscaping.landscape import Landscape
    from ccai.landscaping.coordinatorbase import CoordinatorBase

class LinuxClient(ClientBase):
    """
        Client implementation for hosts running the Linux OS.
    """

    EXT_COMMANDS = CommandsExt
    EXT_CONFIGURE = ConfigureExt

    def __init__(self, lscape: "Landscape", coordinator: "CoordinatorBase",
                 friendly_id:FriendlyIdentifier, device_type: str, device_config: dict):
        """
            Initializes a :class:`LinuxClient` instance.

            :param lscape: The landscape this client belongs to.
            :param coordinator: Coordinator managing this client.
            :param friendly_id: Identifier associated with the client.
            :param device_type: The declared device type.
            :param device_config: Configuration dictionary for the client.
        """
        super().__init__(lscape, coordinator, friendly_id, device_type, device_config)

        self._ext_commands = self.EXT_COMMANDS(self)
        self._ext_configure = self.EXT_CONFIGURE(self)
        return

    @property
    def commands(self) -> CommandsExt:
        """
            Returns the commands extension for this client.
        """
        return self._ext_commands
    
    @property
    def configure(self) -> ConfigureExt:
        """
            Returns the configuration extension for this client.
        """
        return self._ext_configure

    @property
    def ssh(self) -> SshAgent:
        """
            Returns the SSH agent extension for this client.
        """
        sshagent = self._extensions["network/ssh"]
        return sshagent

    def get_default_system_context(self) -> ISystemContext:
        """
            Called to get an ISystemContext instance that is a default system type.
        """
        return self.ssh

    def open_sudo_ssh_session(self, credential: BasicCredential) -> SshSession:
        """
            Opens an SSH session and authenticates ``sudo`` in it with ``sudo -S -v``.

            The password is written to the standard input of the command over the SSH exec channel, it is
            never part of the command line, so it does not show in the remote process list or in the
            command logging.  The session is returned open (it has been entered); the caller closes it
            with :meth:`SshSession.close` and does not enter it again with a ``with`` statement.

            ``sudo`` caches the credential per terminal (or parent process when there is none), and every
            ``run_cmd`` of a non-interactive session is a new shell on a new exec channel, so commands run
            later in the session may still ask for the password.  Pass the password on ``stdin`` to each
            ``sudo -S`` command that needs it.

            :param credential: The credential to use for sudo authentication.

            :returns: The open :class:`SshSession`.

            :raises CommandError: When ``sudo`` does not accept the password.
        """

        session = self.ssh.open_session()

        # The session has to be entered before it can run a command, it connects in '__enter__'.
        session.__enter__()

        authenticated = False
        try:
            # '-S' reads the password from stdin and "-p ''" keeps the password prompt out of stderr.
            # 'sudo -v' updates the user's cached credentials.
            cmd = "sudo -S -p '' -v"
            status, stdout, stderr = session.run_cmd(cmd, stdin=credential.password + "\n")

            if status != 0:
                errmsg = f"Failed to authenticate sudo session. command={cmd}"
                raise CommandError(errmsg, status, stdout, stderr)

            authenticated = True
        finally:
            # No exception is handled here; the session is closed when anything failed, and the
            # exception, whatever its type, propagates.
            if not authenticated:
                session.close()

        return session


import shlex

from ccai.testbase import verification
from ccai.testbase.mocking import Mock

from ccai.credentials.basiccredential import BasicCredential
from ccai.errors.exceptions import CommandError
from ccai.landscaping.clients.linux.linuxclient import LinuxClient

class LocalMagicMock(Mock):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault('recursive', True)
        super().__init__(*args, **kwargs)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return None

class _OrderedSession:
    """
        A stand-in for an SSH session that records the order of the calls it is given.
    """

    def __init__(self, status: int = 0):
        self.events = []
        self.run_kwargs = []
        self._status = status
        return

    def __enter__(self):
        self.events.append("enter")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.events.append("exit")
        return False

    def run_cmd(self, command, **kwargs):
        self.events.append(("run_cmd", command))
        self.run_kwargs.append(kwargs)
        return (self._status, "", "sudo: 1 incorrect password attempt" if self._status else "")

    def close(self):
        self.events.append("close")
        return


def _create_client_with_session(session):
    mock_landscape = LocalMagicMock()
    mock_coordinator = LocalMagicMock()
    mock_friendly_id = LocalMagicMock()
    device_config = {"host": "1.2.3.4"}

    client = LinuxClient(mock_landscape, mock_coordinator, mock_friendly_id, "linux", device_config)

    mock_ssh_agent = LocalMagicMock()
    mock_ssh_agent.open_session.return_value = session
    client._extensions["network/ssh"] = mock_ssh_agent

    return client


def test_linux_client_uses_basic_credential():
    """
    Verifies that LinuxClient.open_sudo_ssh_session accepts a BasicCredential and passes its password
    to 'sudo -S' on the standard input of the command, never on the command line.
    """
    session = _OrderedSession()
    client = _create_client_with_session(session)

    cred = BasicCredential(identifier="test", categories=["basic"], username="myuser", password="my password'$x")

    returned = client.open_sudo_ssh_session(cred)

    verification.assert_true(returned is session)

    run_events = [evt for evt in session.events if isinstance(evt, tuple)]
    verification.assert_equal(len(run_events), 1)

    cmd = run_events[0][1]
    verification.assert_equal(shlex.split(cmd), ["sudo", "-S", "-p", "", "-v"])
    verification.assert_true("my password" not in cmd)
    verification.assert_equal(session.run_kwargs[0].get("stdin"), "my password'$x\n")


def test_open_sudo_ssh_session_enters_the_session_before_it_runs_a_command():
    session = _OrderedSession()
    client = _create_client_with_session(session)

    cred = BasicCredential(identifier="test", categories=["basic"], username="myuser", password="mypassword")

    client.open_sudo_ssh_session(cred)

    verification.assert_equal(session.events[0], "enter")
    verification.assert_true(isinstance(session.events[1], tuple))
    # The session is returned open
    verification.assert_true("close" not in session.events)


def test_open_sudo_ssh_session_closes_the_session_when_sudo_fails():
    session = _OrderedSession(status=1)
    client = _create_client_with_session(session)

    cred = BasicCredential(identifier="test", categories=["basic"], username="myuser", password="S3cr3t-Pa55")

    raised = None
    try:
        client.open_sudo_ssh_session(cred)
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("S3cr3t-Pa55" not in str(raised))
    verification.assert_equal(session.events[-1], "close")

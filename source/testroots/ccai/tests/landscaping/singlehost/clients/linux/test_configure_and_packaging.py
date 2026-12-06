"""
    Regression tests for the Linux client configuration extension and the client source packager.

    Nothing is run on a remote machine.  The SSH session is a recording stand-in that returns
    a canned status for each command, and the package tests work on a temporary source tree.

      * ``install_systemd_service`` stages the files that are installed with ``sudo`` in a
        private folder with an unpredictable name, and removes the folder afterwards;
      * ``enable_no_password_sudo`` checks the status of its first command, requires a
        password for an explicit user, and passes the password to ``sudo -S`` on stdin;
      * the sudoers drop-in file of a user has a name that ``sudo`` does not skip;
      * ``deploy_zip_package_via_ssh`` quotes every remote path and only expands a leading ``~``;
      * ``create_zip_package`` excludes directories and files by their exact name.
"""

from typing import Any, Dict, List, Optional, Tuple

import os
import re
import shlex
import tempfile
import zipfile

from ccai.testbase import verification

from ccai.errors.exceptions import CommandError, SemanticError

from ccai.landscaping.clients.clientsourcepackager import ClientSourcePackager
from ccai.landscaping.clients.linux.ext.configureext import ConfigureExt, sudo_config_file_for_user


REMOTE_HOME = "/home/tester"

SUDO_PASSWORD = "S3cr3t-Pa55"


class _RecordingSession:
    """
        A stand-in for an SSH session, that records the commands and the file pushes that it is
        given.  A command succeeds with empty output unless a canned result matches it.
    """

    def __init__(self, canned_results: Optional[List[Tuple[str, Tuple[int, str, str]]]] = None) -> None:
        """
            Creates the recording session.

            :param canned_results: A list of tuples of a text and the result, status, stdout and stderr,
                                   of the commands that contain the text.
        """
        self.commands: List[str] = []
        self.stdins: List[Optional[str]] = []
        self.pushes: List[Tuple[str, str]] = []
        self._canned_results = canned_results if canned_results is not None else []
        return

    def __enter__(self) -> "_RecordingSession":
        """
            Enters the session scope.

            :returns: The session.
        """
        return self

    def __exit__(self, ex_type: Any, ex_inst: Any, ex_tb: Any) -> bool:
        """
            Exits the session scope.

            :returns: ``False`` so that exceptions propagate.
        """
        return False

    def run_cmd(self, command: str, **kwargs) -> Tuple[int, str, str]:
        """
            Records the command and returns its canned result.

            :param command: The command to run.

            :returns: A tuple of the status, the stdout and the stderr of the command.
        """
        self.commands.append(command)
        self.stdins.append(kwargs.get("stdin", None))

        result = (0, "", "")
        for text, canned in self._canned_results:
            if text in command:
                result = canned
                break

        return result

    def file_push(self, localpath: str, remotepath: str) -> None:
        """
            Records the file push.

            :param localpath: The local path of the file.
            :param remotepath: The remote path that the file is pushed to.
        """
        self.pushes.append((localpath, remotepath))
        return


class _FakeSshAgent:
    """
        A stand-in for the SSH extension of a client, that opens the recording session.
    """

    def __init__(self, session: _RecordingSession) -> None:
        """
            Records the session that is opened.

            :param session: The session that ``open_session`` returns.
        """
        self._session = session
        return

    def open_session(self, basis_session: Any = None, **kwargs) -> _RecordingSession:
        """
            Opens the recording session.

            :param basis_session: The session to base the new session on.

            :returns: The recording session.
        """
        return self._session


class _FakeClient:
    """
        A stand-in for the Linux client that the configuration extension operates on.
    """

    def __init__(self, session: _RecordingSession) -> None:
        """
            Creates the client stand-in.

            :param session: The session that the SSH extension of the client opens.
        """
        self.ipaddr = "10.0.0.9"
        self.ssh = _FakeSshAgent(session)
        return


def _staging_folder_of(session: _RecordingSession) -> str:
    """
        Gets the staging folder that an install created on the session.

        :param session: The session that the install ran on.

        :returns: The path of the staging folder.
    """
    mkstaging_argv = shlex.split(session.commands[0])
    verification.assert_equal(mkstaging_argv[:3], ["mkdir", "-m", "700"])
    verification.assert_equal(len(mkstaging_argv), 4)

    staging_folder = mkstaging_argv[3]
    return staging_folder


# ---------------------------------------------------------------------------
# install_systemd_service() -- the staging of the files that 'sudo' installs
# ---------------------------------------------------------------------------


def test_install_systemd_service_stages_files_in_a_private_folder() -> None:
    session = _RecordingSession()
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    config_ext.install_systemd_service("myservice", "myuser", "local/myservice.service", optfolder="/opt/myservice",
                                       runtime_config_file="local/config.json")

    # The first command creates the folder, for the ssh user only, and fails if the name is taken
    staging_folder = _staging_folder_of(session)
    verification.assert_true(re.match(r"^/tmp/ccai-staging-[0-9a-f]{32}$", staging_folder) is not None)

    # Both files are pushed into the folder, not to a predictable name directly in '/tmp'
    pushes = dict(session.pushes)
    verification.assert_equal(pushes["local/config.json"], staging_folder + "/config.json")
    verification.assert_equal(pushes["local/myservice.service"], staging_folder + "/myservice.service")

    # The files are installed from the folder
    mv_cmd = "sudo mv -f {} /opt/myservice/config.json".format(staging_folder + "/config.json")
    cp_cmd = "sudo cp -f {} /etc/systemd/system/myservice.service".format(staging_folder + "/myservice.service")
    verification.assert_true(mv_cmd in session.commands)
    verification.assert_true(cp_cmd in session.commands)

    # The last command removes the folder
    verification.assert_equal(shlex.split(session.commands[-1]), ["rm", "-fr", staging_folder])
    return


def test_install_systemd_service_uses_a_new_staging_folder_for_each_install() -> None:
    first_session = _RecordingSession()
    first_client = _FakeClient(first_session)
    ConfigureExt(first_client).install_systemd_service("myservice", "myuser", "local/myservice.service")

    second_session = _RecordingSession()
    second_client = _FakeClient(second_session)
    ConfigureExt(second_client).install_systemd_service("myservice", "myuser", "local/myservice.service")

    verification.assert_true(_staging_folder_of(first_session) != _staging_folder_of(second_session))
    return


def test_install_systemd_service_removes_the_staging_folder_when_the_install_fails() -> None:
    session = _RecordingSession(canned_results=[("sudo cp -f", (1, "", "cp: permission denied"))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    raised = None
    try:
        config_ext.install_systemd_service("myservice", "myuser", "local/myservice.service")
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)

    staging_folder = _staging_folder_of(session)
    verification.assert_equal(shlex.split(session.commands[-1]), ["rm", "-fr", staging_folder])
    return


def test_install_systemd_service_stops_when_the_staging_folder_cannot_be_created() -> None:
    session = _RecordingSession(canned_results=[("mkdir -m 700", (1, "", "mkdir: cannot create directory: File exists"))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    raised = None
    try:
        config_ext.install_systemd_service("myservice", "myuser", "local/myservice.service")
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)

    # Nothing is pushed to, or installed from, a folder that this install did not create
    verification.assert_equal(len(session.commands), 1)
    verification.assert_equal(session.pushes, [])
    return


# ---------------------------------------------------------------------------
# enable_no_password_sudo()
# ---------------------------------------------------------------------------


def test_enable_no_password_sudo_raises_a_command_error_when_the_check_fails() -> None:
    # 'sudo' rejected the password, so the check has a status and no answer on stdout
    session = _RecordingSession(canned_results=[("sudo -S", (1, "", "sudo: 1 incorrect password attempt"))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    raised = None
    try:
        config_ext.enable_no_password_sudo(sudo_username="tester", sudo_password=SUDO_PASSWORD)
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true(SUDO_PASSWORD not in str(raised))
    verification.assert_equal(len(session.commands), 1)
    return


def test_enable_no_password_sudo_requires_a_password_for_an_explicit_user() -> None:
    session = _RecordingSession()
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    raised = None
    try:
        config_ext.enable_no_password_sudo(sudo_username="tester")
    except SemanticError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_equal(session.commands, [])
    return


def test_enable_no_password_sudo_does_nothing_when_the_config_exists() -> None:
    session = _RecordingSession(canned_results=[("echo 0 || echo 1", (0, "0\n", ""))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    config_ext.enable_no_password_sudo(sudo_username="tester", sudo_password=SUDO_PASSWORD)

    verification.assert_equal(len(session.commands), 1)
    return


def test_enable_no_password_sudo_passes_the_password_on_stdin() -> None:
    session = _RecordingSession(canned_results=[("echo 0 || echo 1", (0, "1\n", ""))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    config_ext.enable_no_password_sudo(sudo_username="tester", sudo_password=SUDO_PASSWORD)

    verification.assert_equal(len(session.commands), 3)
    for command, stdin in zip(session.commands, session.stdins):
        verification.assert_true(command.startswith("sudo -S -p '' "))
        verification.assert_true(SUDO_PASSWORD not in command)
        verification.assert_equal(stdin, SUDO_PASSWORD + "\n")
    return


def test_enable_no_password_sudo_failure_reports_no_password() -> None:
    session = _RecordingSession(canned_results=[("echo 0 || echo 1", (0, "1\n", "")),
                                                ("visudo", (1, "", "visudo: parse error"))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    raised = None
    try:
        config_ext.enable_no_password_sudo(sudo_username="tester", sudo_password=SUDO_PASSWORD)
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    verification.assert_true("visudo" in str(raised))
    verification.assert_true(SUDO_PASSWORD not in str(raised))
    return


def test_sudo_config_file_name_is_one_that_sudo_does_not_skip() -> None:
    # 'sudo' skips the files of '/etc/sudoers.d' whose name has a '.' or ends with a '~'
    verification.assert_equal(sudo_config_file_for_user("first.last"), "/etc/sudoers.d/77-automation-first_last")
    verification.assert_equal(sudo_config_file_for_user("tester"), "/etc/sudoers.d/77-automation-tester")

    for username in ["first.last", "a.b.c", "tilde~"]:
        file_leaf = os.path.basename(sudo_config_file_for_user(username))
        verification.assert_true("." not in file_leaf)
        verification.assert_true(not file_leaf.endswith("~"))
    return


def test_enable_no_password_sudo_keeps_the_real_user_name_in_the_rule() -> None:
    session = _RecordingSession(canned_results=[("echo 0 || echo 1", (0, "1\n", ""))])
    client = _FakeClient(session)
    config_ext = ConfigureExt(client)

    config_ext.enable_no_password_sudo(sudo_username="first.last", sudo_password=SUDO_PASSWORD)

    verification.assert_equal(len(session.commands), 3)

    check_cmd, group_cmd, config_cmd = session.commands

    verification.assert_true("/etc/sudoers.d/77-automation-first_last" in check_cmd)
    verification.assert_true("usermod -aG sudo first.last" in group_cmd)
    verification.assert_true("/etc/sudoers.d/77-automation-first_last" in config_cmd)
    verification.assert_true("first.last ALL=(ALL) NOPASSWD: ALL" in config_cmd)
    verification.assert_true("77-automation-first.last" not in config_cmd)
    return


# ---------------------------------------------------------------------------
# deploy_zip_package_via_ssh() -- the remote paths
# ---------------------------------------------------------------------------


def _deploy(destination: str, package_env: Dict[str, str], force_update: bool = False) -> _RecordingSession:
    """
        Deploys a package with the recording session, and removes the local environment file that the
        deploy leaves behind.

        :param destination: The destination directory on the remote host.
        :param package_env: The environment variables of the package.
        :param force_update: Indicates if the deploy removes an existing deployment first.

        :returns: The session that recorded the deploy, which has an 'env_file_content' with the bytes
                  of the environment file that was pushed.
    """
    session = _RecordingSession(canned_results=[('echo "$HOME"', (0, REMOTE_HOME + "\n", ""))])

    with tempfile.TemporaryDirectory() as workdir:
        packager = ClientSourcePackager(os.path.join(workdir, "source"), os.path.join(workdir, "cache"))

        packager.deploy_zip_package_via_ssh(session, "automation", package_env, destination, force_update=force_update)

    local_env_file, _ = session.pushes[-1]
    with open(local_env_file, "rb") as envf:
        session.env_file_content = envf.read()
    os.remove(local_env_file)

    return session


def _find_command(session: _RecordingSession, prefix: str) -> str:
    """
        Finds the one command of the session that starts with the prefix.

        :param session: The session that recorded the commands.
        :param prefix: The start of the command.

        :returns: The command.
    """
    found = [cmd for cmd in session.commands if cmd.startswith(prefix)]
    verification.assert_equal(len(found), 1)
    return found[0]


def test_deploy_quotes_every_remote_path() -> None:
    # A destination that the remote shell would split and run a second command from, if it was not quoted
    destination = "~/auto mation; touch pwned"
    expanded = REMOTE_HOME + "/auto mation; touch pwned"
    remote_package = REMOTE_HOME + "/automation.zip"

    session = _deploy(destination, {"NAME": "value"}, force_update=True)

    verification.assert_equal(shlex.split(_find_command(session, "sudo rm -f ")), ["sudo", "rm", "-f", remote_package])
    verification.assert_equal(shlex.split(_find_command(session, "sudo rm -fr ")), ["sudo", "rm", "-fr", expanded])
    verification.assert_equal(shlex.split(_find_command(session, "mkdir -p ")), ["mkdir", "-p", expanded])
    verification.assert_equal(shlex.split(_find_command(session, "unzip ")), ["unzip", "-od", expanded, remote_package])

    # The command of the login shell is one argument, and the paths inside of it are one argument each
    login_shell_commands = [cmd for cmd in session.commands if cmd.startswith("bash -l -c ") and "cd " in cmd]
    verification.assert_equal(len(login_shell_commands), 2)

    rehome_argv = shlex.split(login_shell_commands[0])
    verification.assert_equal(rehome_argv[:3], ["bash", "-l", "-c"])
    verification.assert_equal(len(rehome_argv), 4)
    verification.assert_equal(
        shlex.split(rehome_argv[3]),
        ["cd", expanded + ";", expanded + "/repository-setup/rehome-repository", "--skip-workspaces"])

    setup_argv = shlex.split(login_shell_commands[1])
    verification.assert_equal(len(setup_argv), 4)
    verification.assert_equal(
        shlex.split(setup_argv[3]),
        ["cd", expanded + ";", "EXTRA_POETRY_SETUP_FLAGS=--without dev", expanded + "/development/setup-environment", "reset"])

    # The package and the environment file are pushed to posix paths
    verification.assert_equal(session.pushes[0][1], remote_package)
    verification.assert_equal(session.pushes[-1][1], expanded + "/.env")
    return


def test_deploy_only_expands_a_leading_tilde() -> None:
    session = _deploy("/data/~backup/automation", {})

    verification.assert_equal(shlex.split(_find_command(session, "mkdir -p ")), ["mkdir", "-p", "/data/~backup/automation"])

    session = _deploy("~", {})

    verification.assert_equal(shlex.split(_find_command(session, "mkdir -p ")), ["mkdir", "-p", REMOTE_HOME])
    return


def test_deploy_writes_the_environment_file_with_line_feeds() -> None:
    session = _deploy("~/automation", {"FIRST": "1", "SECOND": "2"})

    verification.assert_equal(session.env_file_content, b"FIRST=1\nSECOND=2\n")
    return


# ---------------------------------------------------------------------------
# create_zip_package() -- the exclusions
# ---------------------------------------------------------------------------


def test_package_excludes_directories_and_files_by_their_exact_name() -> None:
    source_files = [
        "keep.py",
        ".env",
        "docs/readme.txt",
        "docs-extra/keep.txt",
        "workspaces2/keep.txt",
        ".git/config",
        "source/module.py",
        "source/module.pyc",
        "source/docs/keep.txt",
        "source/.git/config",
        "source/.venv/pyvenv.cfg",
        "source/.env",
        "source/.gitignore"
    ]

    expected_names = [
        "docs-extra/keep.txt",
        "keep.py",
        "source/docs/keep.txt",
        "source/module.py",
        "workspaces2/keep.txt"
    ]

    with tempfile.TemporaryDirectory() as workdir:
        source_root = os.path.join(workdir, "source-tree")
        cache_dir = os.path.join(workdir, "cache")

        for source_file in source_files:
            source_file_full = os.path.join(source_root, *source_file.split("/"))
            os.makedirs(os.path.dirname(source_file_full), exist_ok=True)
            with open(source_file_full, "w") as sf:
                sf.write("content")

        packager = ClientSourcePackager(source_root, cache_dir)
        packager.create_zip_package("automation")

        with zipfile.ZipFile(os.path.join(cache_dir, "automation.zip"), mode="r") as zf:
            found_names = sorted([name.replace("\\", "/") for name in zf.namelist()])

    verification.assert_equal(found_names, expected_names)
    return

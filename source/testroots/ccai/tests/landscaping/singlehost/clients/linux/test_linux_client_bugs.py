
import posixpath
import re
import shlex

from ccai.errors.exceptions import CommandError, SemanticError
from ccai.testbase import mocking
from ccai.testbase import verification
from ccai.testbase.mocking import Mock

import ccai.landscaping.clients.linux.ext.commandsext as commandsext_module
from ccai.landscaping.clients.linux.ext.commandsext import CommandsExt
from ccai.landscaping.clients.linux.ext.configureext import ConfigureExt
from ccai.landscaping.clients.linux.linuxclientcoordinator import LinuxClientCoordinator


class LocalMagicMock(Mock):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault('recursive', True)
        super().__init__(*args, **kwargs)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return None


def test_bug_cifs_mount_arguments():
    """
    Regression test for cifs_mount calling session.run_cmd() without arguments.
    """
    mock_client = LocalMagicMock()
    mock_client.ipaddr = "1.2.3.4"

    mock_session = LocalMagicMock()
    mock_session.run_cmd.return_value = (0, "stdout", "stderr")
    mock_session.directory_exists.return_value = True

    mock_sysctx = LocalMagicMock()
    mock_sysctx.open_session.return_value = mock_session
    mock_client.get_default_system_context.return_value = mock_sysctx

    cmd_ext = CommandsExt(mock_client)

    # Act
    cmd_ext.cifs_mount("//server/share", "/mnt/point", "user", "pass")

    # Assert
    # Verify that run_cmd was called with arguments (at least one call, checking the first one which was the bug)
    calls = mock_session.run_cmd.call_args_list
    verification.assert_equal(len(calls) >= 2, True)

    # The first call was the mkdir command which was missing arguments
    mkdir_call = calls[0]
    args, _ = mkdir_call
    verification.assert_equal(len(args) > 0, True)
    verification.assert_equal("mkdir -p" in args[0], True)

def test_bug_cifs_mount_options_inclusion():
    """
    Regression test ensuring cifs_mount passes the credentials to mount.cifs.  They go into a credentials
    file, written over stdin, that the mount command names with ``-o credentials=<file>``; the option values
    are not wrapped in double quotes, mount.cifs does not strip quotes.
    """
    cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", "")] * 5)

    # Act
    cmd_ext.cifs_mount("//server/share", "/mnt/point", "myuser", "mypass", domain="mydomain")

    # Assert
    commands = _run_commands(mock_session)
    credentials_file = _credentials_file_of(commands)

    verification.assert_equal(_run_stdins(mock_session)[2], "username=myuser\npassword=mypass\ndomain=mydomain\n")

    argv = shlex.split(commands[3])
    expected_argv = [
        "mount", "-t", "cifs", "-o", f"credentials={credentials_file}",
        "//server/share", "/mnt/point"
    ]
    verification.assert_equal(argv, expected_argv)
    verification.assert_equal('"' in commands[3], False)

def test_bug_unpacking_order():
    """
    Regression test for variable unpacking order in CommandsExt methods.
    It was unpacking as status, stderr, stdout. Should be status, stdout, stderr.
    """
    mock_client = LocalMagicMock()
    mock_client.ipaddr = "1.2.3.4"

    mock_session = LocalMagicMock()
    # Return distinct strings to identify which is which
    # standard return is (status, stdout, stderr)
    mock_session.run_cmd.return_value = (1, "MY_STDOUT", "MY_STDERR")
    mock_session.directory_exists.return_value = True

    mock_sysctx = LocalMagicMock()
    mock_sysctx.open_session.return_value = mock_session
    mock_client.get_default_system_context.return_value = mock_sysctx

    cmd_ext = CommandsExt(mock_client)

    # Patch format_command_result to verify what arguments are passed to it.
    # The code passes stdout and stderr to format_command_result when status != 0.

    with mocking.create_module_patch(commandsext_module, "format_command_result") as mock_fmt:
        mock_fmt.return_value = "Formatted Error"

        # We need to suppress the exception or catch it
        try:
            cmd_ext.cifs_mount("//server/share", "/mnt/point", "user", "pass")
        except CommandError:
            # Expected: the mocked non-zero status makes cifs_mount raise; only the arguments
            # passed to format_command_result are verified below.
            pass

        # check call to format_command_result
        # The signature in code: format_command_result(errmsg, mount_cmd, status, stdout, stderr, exp_status=0)

        verification.assert_equal(mock_fmt.call_count > 0, True)

        args, _ = mock_fmt.call_args
        # args[3] is stdout, args[4] is stderr

        verification.assert_equal(args[3], "MY_STDOUT")
        verification.assert_equal(args[4], "MY_STDERR")

def test_bug_sudo_method_name():
    """
    Regression test for the method name typo in ConfigureExt.
    Should be enable_no_password_sudo.
    """
    mock_client = LocalMagicMock()
    config_ext = ConfigureExt(mock_client)

    verification.assert_equal(hasattr(config_ext, "enable_no_password_sudo"), True)
    verification.assert_equal(hasattr(config_ext, "enabled_no_password_sudo"), False)

def test_bug_coordinator_ssh_requirement():
    """
    Regression test for LinuxClientCoordinator.MUST_INCLUDE_SSH = True
    """
    verification.assert_equal(getattr(LinuxClientCoordinator, "MUST_INCLUDE_SSH", False), True)


def test_install_systemd_service_runtime_config_file_push():
    """
    Test that install_systemd_service pushes runtime_config_file to a temp location
    and then moves it to the destination using sudo.
    """
    mock_client = LocalMagicMock()
    mock_client.ipaddr = "1.2.3.4"

    mock_session = LocalMagicMock()
    mock_session.run_cmd.return_value = (0, "stdout", "stderr")
    mock_session.is_service_running.return_value = False

    mock_client.ssh.open_session.return_value = mock_session

    config_ext = ConfigureExt(mock_client)

    svcname = "myservice"
    svcuser = "myuser"
    source_svc_config = "local/service.service"
    optfolder = "/opt/myservice"
    runtime_config = "local/config.json"

    # Act
    config_ext.install_systemd_service(svcname, svcuser, source_svc_config, optfolder=optfolder, runtime_config_file=runtime_config)

    # Assert
    # Check that file_push was called with a tmp path as destination
    # We expect session.file_push(runtime_config, tmp_path)
    # tmp_path should start with /tmp and end with config.json
    push_calls = mock_session.file_push.call_args_list

    # There are two pushes: one for runtime_config, one for source_svc_config
    # We need to find the one for runtime_config
    runtime_push_found = False
    tmp_runtime_path = None

    for args, _ in push_calls:
        src, dst = args
        if src == runtime_config:
            runtime_push_found = True
            verification.assert_equal(dst.startswith("/tmp/"), True)
            verification.assert_equal(dst.endswith("config.json"), True)
            tmp_runtime_path = dst
            break

    verification.assert_equal(runtime_push_found, True)

    # Check that sudo mv was called to move it to optfolder
    dest_runtime_path = posixpath.join(optfolder, "config.json")
    # We used shlex.quote in the code.
    quoted_tmp = shlex.quote(tmp_runtime_path)
    quoted_dest = shlex.quote(dest_runtime_path)

    mv_found = False
    for call_args in mock_session.run_cmd.call_args_list:
        cmd = call_args[0][0]
        if f"mv -f {quoted_tmp} {quoted_dest}" in cmd:
                mv_found = True
                break

    verification.assert_equal(mv_found, True)

    # Check that sudo chown was called for the file
    quoted_user = shlex.quote(svcuser)
    chown_pattern = f"chown {quoted_user}: {quoted_dest}"

    chown_found = False
    for call_args in mock_session.run_cmd.call_args_list:
        cmd = call_args[0][0]
        if chown_pattern in cmd:
                chown_found = True
                break

    verification.assert_equal(chown_found, True)


def _create_cifs_command_ext(run_cmd_results):
    """
        Creates a :class:`CommandsExt` over a mocked client whose session returns the given run_cmd results.

        :returns: A tuple of the extension, the mocked session and the mocked client (keep the client alive,
                  the extension only holds a weak reference to it).
    """
    mock_client = LocalMagicMock()
    mock_client.ipaddr = "1.2.3.4"

    scripted_results = list(run_cmd_results)

    def scripted_run_cmd(*args, **kwargs):
        result = scripted_results.pop(0)
        return result

    mock_session = LocalMagicMock()
    mock_session.run_cmd.side_effect = scripted_run_cmd
    mock_session.directory_exists.return_value = True

    mock_sysctx = LocalMagicMock()
    mock_sysctx.open_session.return_value = mock_session
    mock_client.get_default_system_context.return_value = mock_sysctx

    cmd_ext = CommandsExt(mock_client)
    return cmd_ext, mock_session, mock_client


def _run_commands(mock_session):
    """
        Returns the commands passed to the mocked session's run_cmd.
    """
    commands = []
    for args, _ in mock_session.run_cmd.call_args_list:
        commands.append(args[0])
    return commands


def _run_stdins(mock_session):
    """
        Returns the stdin passed with each command to the mocked session's run_cmd (None when there was none).
    """
    stdins = []
    for _, kwargs in mock_session.run_cmd.call_args_list:
        stdins.append(kwargs.get("stdin", None))
    return stdins


def _credentials_file_of(commands):
    """
        Returns the credentials file of a CIFS mount from the 'umask 077 && cat > <file>' command, after checking
        that the file is in the private staging folder that the 'mkdir -m 700' command created.
    """
    mkstaging_argv = shlex.split(commands[1])
    verification.assert_equal(mkstaging_argv[:3], ["mkdir", "-m", "700"])
    staging_folder = mkstaging_argv[3]
    verification.assert_true(re.fullmatch(r"/tmp/ccai-staging-[0-9a-f]{32}", staging_folder) is not None)

    write_cmd = commands[2]
    verification.assert_true(write_cmd.startswith("umask 077 && cat > "))
    credentials_file = shlex.split(write_cmd[len("umask 077 && cat > "):])[0]
    verification.assert_equal(posixpath.dirname(credentials_file), staging_folder)

    verification.assert_equal(shlex.split(commands[-1]), ["rm", "-fr", staging_folder])
    return credentials_file


def test_cifs_mount_passes_credential_characters_literally():
    """
        Spaces, quotes, backslashes and shell metacharacters in the credentials reach mount.cifs unchanged:
        they are written to the credentials file over stdin and are on no command line.
    """
    password = 'pa"ss\\$(id)=x\'y'
    cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", "")] * 5)

    cmd_ext.cifs_mount("//server/share", "/mnt/point", "my user", password)

    commands = _run_commands(mock_session)
    _credentials_file_of(commands)
    verification.assert_equal(_run_stdins(mock_session)[2], f"username=my user\npassword={password}\n")
    for cmd in commands:
        verification.assert_true(password not in cmd)
        verification.assert_true("$(id)" not in cmd)


def test_cifs_mount_passes_a_password_with_a_comma_in_the_credentials_file():
    """
        A password containing a comma, which mount.cifs cannot parse from its options, is passed in the
        credentials file like any other, and neither in the ``-o`` option nor in PASSWD.
    """
    cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", "")] * 5)

    cmd_ext.cifs_mount("//server/share", "/mnt/point", "myuser", "pa,ss", domain="mydomain")

    commands = _run_commands(mock_session)
    _credentials_file_of(commands)
    verification.assert_equal(_run_stdins(mock_session)[2], "username=myuser\npassword=pa,ss\ndomain=mydomain\n")
    for cmd in commands:
        verification.assert_true("pa,ss" not in cmd)
        verification.assert_true("PASSWD" not in cmd)


def test_cifs_mount_without_credentials_runs_a_plain_mount():
    cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", "")] * 2)

    cmd_ext.cifs_mount("//server/share", "/mnt/point")

    commands = _run_commands(mock_session)
    verification.assert_equal(len(commands), 2)
    verification.assert_equal(shlex.split(commands[1]), ["mount", "-t", "cifs", "//server/share", "/mnt/point"])
    verification.assert_equal(_run_stdins(mock_session), [None, None])


def test_cifs_mount_removes_the_credentials_when_the_mount_fails():
    cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", ""), (0, "", ""), (0, "", ""),
                                                                   (32, "", "mount error(13): Permission denied"),
                                                                   (0, "", "")])

    raised = None
    try:
        cmd_ext.cifs_mount("//server/share", "/mnt/point", "myuser", "s3cret-value")
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    commands = _run_commands(mock_session)
    verification.assert_equal(len(commands), 5)
    # The last command removes the staging folder that holds the credentials file
    _credentials_file_of(commands)


def test_cifs_mount_stops_when_the_staging_folder_cannot_be_created():
    cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", ""), (1, "", "mkdir: File exists")])

    raised = None
    try:
        cmd_ext.cifs_mount("//server/share", "/mnt/point", "myuser", "s3cret-value")
    except CommandError as xcpt:
        raised = xcpt

    verification.assert_true(raised is not None)
    # Nothing is written to, or mounted from, a folder that this mount did not create
    verification.assert_equal(len(_run_commands(mock_session)), 2)
    verification.assert_true("s3cret" not in str(raised))


def test_cifs_mount_rejects_a_line_break_in_the_credentials():
    for username, password, domain in [("my\nuser", "pass", None), ("myuser", "pa\nss", None), ("myuser", "pass", "dom\r")]:
        cmd_ext, mock_session, mock_client = _create_cifs_command_ext([])

        raised = None
        try:
            cmd_ext.cifs_mount("//server/share", "/mnt/point", username, password, domain=domain)
        except SemanticError as xcpt:
            raised = xcpt

        verification.assert_true(raised is not None)
        verification.assert_true("pa\nss" not in str(raised))
        verification.assert_equal(mock_session.run_cmd.call_count, 0)


def test_create_cifs_mount_command_never_puts_a_password_on_the_command_line():
    # With a credentials file the command carries no credentials.
    cmd = commandsext_module.create_cifs_mount_command("//server/share", "/mnt/point", credentials_file="/tmp/x/creds")
    verification.assert_equal(shlex.split(cmd), ["mount", "-t", "cifs", "-o", "credentials=/tmp/x/creds",
                                                 "//server/share", "/mnt/point"])


def test_create_cifs_mount_command_keeps_the_deprecated_credentials_parameters():
    """
        Callers written against 1.5.0 that pass the credentials still get that release's command (deprecated);
        combining them with a credentials file is refused without showing the password.
    """
    cmd = commandsext_module.create_cifs_mount_command("//server/share", "/mnt/point", username="myuser", password="s3cret")
    verification.assert_equal(shlex.split(cmd), ["mount", "-t", "cifs", "-o", "username=myuser,password=s3cret",
                                                 "//server/share", "/mnt/point"])

    redacted = commandsext_module.create_cifs_mount_command("//server/share", "/mnt/point", username="myuser",
                                                            password="s,3cret", redact_password=True)
    verification.assert_equal(shlex.split(redacted), ["env", "PASSWD=***", "mount", "-t", "cifs", "-o", "username=myuser",
                                                      "//server/share", "/mnt/point"])

    raised = None
    try:
        commandsext_module.create_cifs_mount_command("//server/share", "/mnt/point", password="s3cret",
                                                     credentials_file="/tmp/x/creds")
    except SemanticError as xcpt:
        raised = xcpt
    verification.assert_true(raised is not None)
    verification.assert_true("s3cret" not in str(raised))


def test_cifs_mount_rejects_a_comma_in_the_username_or_domain():
    """
        A comma in the user name or the domain cannot be passed to mount.cifs, so it raises a SemanticError
        naming the option before any command runs on the client.
    """
    for username, domain, option_name in [("my,user", None, "username"), ("myuser", "my,domain", "domain")]:
        cmd_ext, mock_session, mock_client = _create_cifs_command_ext([])

        raised = None
        try:
            cmd_ext.cifs_mount("//server/share", "/mnt/point", username, "pass", domain=domain)
        except SemanticError as xcpt:
            raised = xcpt

        verification.assert_equal(raised is not None, True)
        verification.assert_equal(f"'{option_name}' cannot contain a comma" in str(raised), True)
        verification.assert_equal(mock_session.run_cmd.call_count, 0)


def test_cifs_mount_failure_redacts_the_password():
    """
        The command reported for a failing CIFS mount names the credentials file and holds no password,
        whatever characters the password has.
    """
    for password in ["s3cret-value", "s3cret,value"]:
        cmd_ext, mock_session, mock_client = _create_cifs_command_ext([(0, "", ""), (0, "", ""), (0, "", ""),
                                                                       (1, "MY_STDOUT", "MY_STDERR"), (0, "", "")])

        raised = None
        try:
            cmd_ext.cifs_mount("//server/share", "/mnt/point", "myuser", password)
        except CommandError as xcpt:
            raised = xcpt

        verification.assert_equal(raised is not None, True)
        message = str(raised)
        verification.assert_equal("credentials=/tmp/ccai-staging-" in message, True)
        verification.assert_equal("s3cret" in message, False)

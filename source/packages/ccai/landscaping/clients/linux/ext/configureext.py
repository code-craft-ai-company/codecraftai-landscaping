"""
    .. module:: configureext
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the configureext functionality.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []


from typing import List, Optional, TYPE_CHECKING

import os
import posixpath
import re
import secrets
import shlex
import weakref

from ccai.errors.exceptions import CommandError, SemanticError

from ccai.credentials.sshcredential import SshCredential
from ccai.xmodules.xformatting import format_command_result

from ccai.landscaping.clients.clientsourcepackager import ClientSourcePackager
from ccai.interop.protocols.ssh.sshsession import SshSession


if TYPE_CHECKING:
    from ccai.landscaping.clients.linux.linuxclient import LinuxClient


TEMPLATE_FILE_SUDO_CONFIG = "/etc/sudoers.d/77-automation-{username}"

# The characters that cannot be used in the name of a file in '/etc/sudoers.d'.  The sudoers
# '@includedir' directive skips the files whose name contains a '.' or ends with a '~'.
SUDO_CONFIG_UNUSABLE_NAME_CHARS = (".", "~")

# The prefix of the private folder, in the remote '/tmp', that files are staged in before
# they are installed with 'sudo'.
TEMPLATE_REMOTE_STAGING_FOLDER = "/tmp/ccai-staging-{token}"


def sudo_config_file_for_user(username: str) -> str:
    """
        Gets the path of the sudoers drop-in file that is used for a user.  The characters of the
        user name that would make 'sudo' skip the file are replaced with an underscore, the rule
        inside of the file keeps the real user name.

        :param username: The name of the user that the drop-in file is for.

        :returns: The path of the drop-in file in '/etc/sudoers.d'.
    """
    safe_username = username
    for unusable_char in SUDO_CONFIG_UNUSABLE_NAME_CHARS:
        safe_username = safe_username.replace(unusable_char, "_")

    user_cfg_file = TEMPLATE_FILE_SUDO_CONFIG.format(username=safe_username)

    return user_cfg_file


class ConfigureExt:
    """
        Extension that configures a Linux client for automation.
    """

    REQUIRED_SYSTEM_PACKAGES = [
        'build-essential',
        'python3-dev',
        'zip'
    ]

    def __init__(self, client: "LinuxClient"):
        """
            Creates a :class:`ConfigureExt` instance bound to a client.

            :param client: The :class:`LinuxClient` this extension operates on.
        """
        self._client_ref = weakref.ref(client)
        return

    @property
    def client(self) -> "LinuxClient":
        """
            Returns the owning :class:`LinuxClient` instance.
        """
        return self._client_ref()

    def deploy_source_package(self, source_root: str, package_name: str, remote_source_root: str, cache_dir: Optional[str] = None,
                              force_repackage: Optional[bool]=False, force_deploy: Optional[bool]=False, basis_session: Optional[SshSession] = None):
        """
            Packages and deploys a source archive to the remote client.

            :param source_root: Local path to the source root directory.
            :param package_name: Name of the package archive to create/deploy.
            :param remote_source_root: Remote directory where the source is deployed.
            :param cache_dir: Directory used to store cached packages.
            :param force_repackage: Recreate the package even if it exists.
            :param force_deploy: Force the deployment even if already installed.
            :param basis_session: Optional session to base operations on.
        """

        client = self.client

        if cache_dir is None:
            cache_dir = os.path.join(source_root, ".cache")
        
        packager = ClientSourcePackager(source_root, cache_dir)

        skip_if_exists = not force_repackage

        packager.create_zip_package(package_name, skip_if_exists=skip_if_exists)

        source_env = packager.get_environment()

        with client.ssh.open_session(basis_session=basis_session) as session:

            python_version = self.get_python_version(basis_session=session)
            python_path_list = [
                f"{remote_source_root}/source/packages",
                f"{remote_source_root}/source/testroots/testplus",
                f"{remote_source_root}/.venv/lib/{python_version}/site-packages"
            ]
            python_path = ":".join(python_path_list)
        
            install_env = source_env.copy()
            install_env["PYTHON_VERSION"] = python_version
            install_env["PYTHONPATH"] = python_path

            packager.deploy_zip_package_via_ssh(session, package_name, install_env, remote_source_root, force_update=force_deploy)

        return


    def enable_no_password_sudo(self, sudo_username: Optional[str] = None, sudo_password: Optional[str] = None,
                                 basis_session: Optional[SshSession] = None):
        """
            Enables passwordless sudo for a given user on the remote machine.

            :param sudo_username: User name that should be granted sudo access.
            :param sudo_password: Password for the sudo user.  It is written to the standard input of each
                                  ``sudo -S`` command and is never part of a command line.
            :param basis_session: Optional session to base operations on.
        """
        
        client = self.client

        if sudo_username is None:
            sshcred: SshCredential = client.get_credentials_by_category("ssh")[0]

            sudo_username = sshcred.username
            sudo_password = sshcred.password

        if sudo_password is None:
            errmsg = "A 'sudo_password' is required in order to enable no password sudo for user `{}`.".format(sudo_username)
            raise SemanticError(errmsg)

        user_cfg_file = sudo_config_file_for_user(sudo_username)

        # Every 'sudo' reads the password from the standard input of its command, which the SSH
        # layer writes to the exec channel, so the password is never part of a command line, the
        # remote process list, the command logging or an error report.  "-p ''" keeps the password
        # prompt out of stderr.
        sudo_stdin = sudo_password + "\n"

        with client.ssh.open_session(basis_session=basis_session) as session:

            inner_cmd = f"[[ -f {shlex.quote(user_cfg_file)} ]] && echo 0 || echo 1"
            sudo_file_exists_cmd = f"sudo -S -p '' bash -c {shlex.quote(inner_cmd)}"
            status, stdout, stderr = session.run_cmd(sudo_file_exists_cmd, stdin=sudo_stdin)
            if status != 0:
                # The check itself failed, for example when 'sudo' rejected the password, so there
                # is no answer to parse.
                errmsg = format_command_result(f"Error while checking for the sudo config of user `{sudo_username}`.",
                                            sudo_file_exists_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            if stdout.strip() == "1":

                sudo_grp_cmd = f"sudo -S -p '' usermod -aG sudo {shlex.quote(sudo_username)}"
                status, stdout, stderr = session.run_cmd(sudo_grp_cmd, stdin=sudo_stdin)
                if status != 0:
                    errmsg = format_command_result(f"Error while attempting to add `{sudo_username}` to the 'sudo' user group.",
                                                sudo_grp_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)

                # 'visudo' reads the rule from the pipe inside of the 'bash -c' command, and 'sudo' reads
                # only the password line from the standard input of the command.
                sudo_line = f"{sudo_username} ALL=(ALL) NOPASSWD: ALL"
                inner_cfg_cmd = f"printf '%s\\n' {shlex.quote(sudo_line)} | EDITOR='tee -a' visudo -f {shlex.quote(user_cfg_file)}"
                sudo_user_cfg_cmd = f"sudo -S -p '' bash -c {shlex.quote(inner_cfg_cmd)}"
                status, stdout, stderr = session.run_cmd(sudo_user_cfg_cmd, stdin=sudo_stdin)
                if status != 0:
                    errmsg = format_command_result(f"Error while installing sudo config for user `{sudo_username}`.",
                                                sudo_user_cfg_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)
        
        return
    

    def get_python_version(self, basis_session: Optional[SshSession] = None):
        """
            Queries the remote machine for its Python version string.

            :param basis_session: Optional session to base operations on.

            :returns: The ``major.minor`` version string.
        """

        client = self.client

        python_version = None

        with client.ssh.open_session(basis_session=basis_session) as session:

            getpyver_cmd = "python3 -c \"import platform; print('python{}.{}'.format(*platform.python_version_tuple()[:2]))\""
            status, stdout, stderr = session.run_cmd(getpyver_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to get the python version from the remote machine.",
                                            getpyver_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            python_version = stdout.strip()

        return python_version


    def install_required_system_packages(self, basis_session: Optional[SshSession] = None):
        """
            Installs packages required for the automation environment.

            :param basis_session: Optional session to base operations on.
        """

        self.system_packages_install(self.REQUIRED_SYSTEM_PACKAGES, basis_session=basis_session)

        return


    def install_systemd_service(self, svcname: str, svcuser: str, source_svc_config_file: str, pidfolder: Optional[str] =  None,
                                optfolder: Optional[str] =  None, runtime_config_file: Optional[str] = None, basis_session: Optional[SshSession] = None):
        """
            Installs and enables a systemd service on the remote machine.

            :param svcname: The service name to install.
            :param svcuser: The user that owns the service.
            :param source_svc_config_file: Path to the local service configuration file.
            :param pidfolder: Optional pid directory path.
            :param optfolder: Optional opt directory path.
            :param runtime_config_file: Optional runtime configuration file to deploy.
            :param basis_session: Optional session to base operations on.
        """

        client = self.client

        # The files that are installed with 'sudo' are staged in a folder that only the ssh user
        # can get into, and whose name another user of the remote machine cannot predict.
        staging_folder = TEMPLATE_REMOTE_STAGING_FOLDER.format(token=secrets.token_hex(16))

        with client.ssh.open_session(basis_session=basis_session) as session:

            # 'mkdir' without '-p' fails if anything, including a symbolic link, already has the
            # name, so a folder that this command created is known to be ours.
            mkstaging_cmd = f"mkdir -m 700 {shlex.quote(staging_folder)}"
            status, stdout, stderr = session.run_cmd(mkstaging_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to create the staging folder for `{svcname}`.",
                                            mkstaging_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            try:
                self._install_systemd_service_from_staging(staging_folder, svcname, svcuser, source_svc_config_file, pidfolder=pidfolder,
                    optfolder=optfolder, runtime_config_file=runtime_config_file, basis_session=session)
            finally:
                # No exception is handled here, the staging folder is removed whether or not the install worked.
                rmstaging_cmd = f"rm -fr {shlex.quote(staging_folder)}"
                session.run_cmd(rmstaging_cmd)

        return


    def _install_systemd_service_from_staging(self, staging_folder: str, svcname: str, svcuser: str, source_svc_config_file: str,
                                              pidfolder: Optional[str] =  None, optfolder: Optional[str] =  None,
                                              runtime_config_file: Optional[str] = None, basis_session: Optional[SshSession] = None):
        """
            Performs the steps of :meth:`install_systemd_service`.  The files that are pushed to the remote
            machine are staged in the private staging folder that was created for the install.

            :param staging_folder: The private folder on the remote machine to stage the pushed files in.
            :param svcname: The service name to install.
            :param svcuser: The user that owns the service.
            :param source_svc_config_file: Path to the local service configuration file.
            :param pidfolder: Optional pid directory path.
            :param optfolder: Optional opt directory path.
            :param runtime_config_file: Optional runtime configuration file to deploy.
            :param basis_session: Optional session to base operations on.
        """

        client = self.client

        final_dest_svc_config_file = f"/etc/systemd/system/{svcname}.service"
        tmp_dest_svc_config_file = posixpath.join(staging_folder, f"{svcname}.service")

        with client.ssh.open_session(basis_session=basis_session) as session:

            if optfolder is not None:
                mkdir_cmd = f"sudo mkdir -p {shlex.quote(optfolder)}"
                status, stdout, stderr = session.run_cmd(mkdir_cmd)
                if status != 0:
                    errmsg = format_command_result(f"Error while attempting to create the opt folder for `{svcname}`.",
                                                mkdir_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)

                chown_cmd = f"sudo chown {shlex.quote(svcuser)}: {shlex.quote(optfolder)}"
                status, stdout, stderr = session.run_cmd(chown_cmd)
                if status != 0:
                    errmsg = format_command_result(f"Error while attempting to change the ownership of the opt folder for `{svcname}`.",
                                                chown_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)
                
                if runtime_config_file is not None:

                    dest_base_name = os.path.basename(runtime_config_file)
                    dest_runtime_config_file = posixpath.join(optfolder, dest_base_name)
                    tmp_runtime_config_file = posixpath.join(staging_folder, dest_base_name)

                    session.file_push(runtime_config_file, tmp_runtime_config_file)

                    mv_cmd = f"sudo mv -f {shlex.quote(tmp_runtime_config_file)} {shlex.quote(dest_runtime_config_file)}"
                    status, stdout, stderr = session.run_cmd(mv_cmd)
                    if status != 0:
                        errmsg = format_command_result(f"Error while attempting to move `{dest_base_name}` to `{optfolder}`.",
                                                    mv_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                        raise CommandError(errmsg, status, stdout, stderr)

                    chown_rt_cmd = f"sudo chown {shlex.quote(svcuser)}: {shlex.quote(dest_runtime_config_file)}"
                    status, stdout, stderr = session.run_cmd(chown_rt_cmd)
                    if status != 0:
                        errmsg = format_command_result(f"Error while attempting to change ownership of `{dest_base_name}`.",
                                                    chown_rt_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                        raise CommandError(errmsg, status, stdout, stderr)

            if pidfolder is not None:
                mkdir_cmd = f"sudo mkdir -p {shlex.quote(pidfolder)}"
                status, stdout, stderr = session.run_cmd(mkdir_cmd)
                if status != 0:
                    errmsg = format_command_result(f"Error while attempting to create the pid folder for `{svcname}`.",
                                                mkdir_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)

                chown_cmd = f"sudo chown {shlex.quote(svcuser)}: {shlex.quote(pidfolder)}"
                status, stdout, stderr = session.run_cmd(chown_cmd)
                if status != 0:
                    errmsg = format_command_result(f"Error while attempting to change the ownership of pid folder for `{svcname}`.",
                                                chown_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)

            stop_svc_cmd = f"sudo systemctl stop {shlex.quote(svcname)}"
            session.run_cmd(stop_svc_cmd)

            rm_svc_cfg_cmd = f"sudo rm -f {shlex.quote(final_dest_svc_config_file)}"
            status, stdout, stderr = session.run_cmd(rm_svc_cfg_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to remove the config file for `{svcname}` service.",
                                            rm_svc_cfg_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            session.file_push(source_svc_config_file, tmp_dest_svc_config_file)

            enable_svc_cmd = f"sudo cp -f {shlex.quote(tmp_dest_svc_config_file)} {shlex.quote(final_dest_svc_config_file)}"
            status, stdout, stderr = session.run_cmd(enable_svc_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to install `{svcname}` service config file.",
                                            enable_svc_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            chown_cmd = f"sudo chown root {shlex.quote(final_dest_svc_config_file)}"
            status, stdout, stderr = session.run_cmd(chown_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to change `{svcname}` service config file owner.",
                                            chown_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            chmod_cmd = f"sudo chmod 644 {shlex.quote(final_dest_svc_config_file)}"
            status, stdout, stderr = session.run_cmd(chmod_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to change `{svcname}` service config permissions.",
                                            chmod_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            daemon_reload_cmd = f"sudo systemctl daemon-reload"
            status, stdout, stderr = session.run_cmd(daemon_reload_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to reload systemclt daemon.",
                                            daemon_reload_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            start_svc_cmd = f"sudo systemctl enable {shlex.quote(svcname)}"
            status, stdout, stderr = session.run_cmd(start_svc_cmd)
            if status != 0:
                errmsg = format_command_result(f"Error while attempting to start `{svcname}` service.",
                                            start_svc_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)

            if not self.is_service_running(svcname, basis_session=session):

                start_svc_cmd = f"sudo systemctl start {shlex.quote(svcname)}"
                status, stdout, stderr = session.run_cmd(start_svc_cmd)
                if status != 0:
                    errmsg = format_command_result(f"Error while attempting to start `{svcname}` service.",
                                                start_svc_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)

        return
    

    def is_service_running(self, svcname: str, basis_session: Optional[SshSession] = None):
        """
            Checks if a systemd service is running on the remote machine.

            :param svcname: Name of the service to query.
            :param basis_session: Optional session to base operations on.

            :returns: ``True`` if the service is running, otherwise ``False``.
        """

        client = self.client

        svc_running = False

        with client.ssh.open_session(basis_session=basis_session) as session:
            chk_svc_running_cmd = f"systemctl is-active --quiet {shlex.quote(svcname)} && echo $?"
            status, stdout, stderr = session.run_cmd(chk_svc_running_cmd)
            if status != 0:
                if stderr != "":
                    errmsg = format_command_result(f"Error while attempting to start `{svcname}` service.",
                                                chk_svc_running_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                    raise CommandError(errmsg, status, stdout, stderr)
                else:
                    svc_running = False
            else:
                svc_running = True

        return svc_running
    

    def system_packages_install(self, packages_to_install: List[str], basis_session: Optional[SshSession] = None):
        """
            Installs a list of system packages on the remote host.

            :param packages_to_install: List of package names to install.
            :param basis_session: Optional session to base operations on.
        """

        client = self.client

        with client.ssh.open_session(basis_session=basis_session) as session:

            for package in packages_to_install:
                package_escaped = re.escape(package)
                pattern = f"^{package_escaped}/"
                ensure_cmd = f"apt list --installed | grep -E {shlex.quote(pattern)}"
                status, stdout, stderr = session.run_cmd(ensure_cmd)
                if status != 0:
                    # If the package is not found, install it.
                    install_cmd = f"sudo DEBIAN_FRONTEND=noninteractive apt -yq install {shlex.quote(package)}"
                    status, stdout, stderr = session.run_cmd(install_cmd)
                    if status != 0:
                        errmsg = format_command_result(f"Error while attempting to install the `{package}` system package.",
                                                    install_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                        raise CommandError(errmsg, status, stdout, stderr)

        return


    def system_packages_update(self, basis_session: Optional[SshSession] = None):
        """
            Updates the system package index on the remote client using apt.

            :param basis_session: Optional existing SSH session to reuse.
        """

        client = self.client

        with client.ssh.open_session(basis_session=basis_session) as session:

            apt_update_cmd = f"sudo apt update"
            status, stdout, stderr = session.run_cmd(apt_update_cmd)
            if status != 0:
                errmsg = format_command_result("Error attempting to the apt package list.",
                                            apt_update_cmd, status, stdout, stderr, exp_status=[0], target=client.ipaddr)
                raise CommandError(errmsg, status, stdout, stderr)
            
        return

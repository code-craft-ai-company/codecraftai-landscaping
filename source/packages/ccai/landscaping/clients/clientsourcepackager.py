"""
    .. module:: clientsourcepackager
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the clientsourcepackager functionality.

    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []

from typing import Dict

import fnmatch
import hashlib
import os
import posixpath
import shlex
import tempfile
import zipfile

from ccai.xmodules.xlogging.enhancedloggers import getEnhancedLogger

from ccai.interop.interfaces.isystemcontext import ISystemContext


logger = getEnhancedLogger()

class ClientSourcePackager:
    """
        Packages a client source tree for deployment to remote hosts.
    """

    EXCLUDE_DIRECTORY_LEAFS = [
        ".cache",
        ".git",
        ".venv",
        ".vscode",
        "docs",
        "userguide",
        "workspaces"
    ]

    EXCLUDE_FILE_LEAFS = [
        ".gitattributes",
        ".gitignore",
        ".env"
    ]

    EXCLUDE_FILENAME_MATCHES = [
        "*.pyc"
    ]

    def __init__(self, source_root: str, cache_dir: str):
        """
            Creates a :class:`ClientSourcePackager` used to package and deploy client source trees.

            :param source_root: The root directory of the source tree.
            :param cache_dir: Directory used to store cached package archives.
        """
        self._source_root = os.path.abspath(os.path.expandvars(os.path.expanduser(source_root)))
        self._cache_dir = os.path.abspath(os.path.expandvars(os.path.expanduser(cache_dir)))
        return
    
    def create_zip_package(self, package_name: str, compresslevel: int=7, skip_if_exists=True):
        """
            Creates a zip archive of the source tree.

            :param package_name: Name of the package to create.
            :param compresslevel: Compression level to use.
            :param skip_if_exists: Skip creation if the package already exists.
        """

        package_name = package_name.strip()
        if not package_name.endswith(".zip"):
            package_name = f"{package_name}.zip"

        package_base, _ = os.path.splitext(package_name)
        package_digest_name = f"{package_base}.sha256"

        if not os.path.exists(self._cache_dir):
            os.makedirs(self._cache_dir)

        zipfilename = os.path.join(self._cache_dir, package_name)
        digestfilename = os.path.join(self._cache_dir, package_digest_name)

        if os.path.exists(zipfilename) and os.path.exists(digestfilename):

            if skip_if_exists:
                print(f"Using pre-existing cached package {zipfilename}.")
                return
            
        if os.path.exists(zipfilename):

            print(f"Removing pre-existing cached package {zipfilename}.")
            os.remove(zipfilename)

        if os.path.exists(digestfilename):
            os.remove(digestfilename)

        with zipfile.ZipFile(zipfilename, mode='w', compression=zipfile.ZIP_DEFLATED, compresslevel=compresslevel) as zf:

            sroot_path_len = len(self._source_root)

            for dirpath, dirnames, filenames in os.walk(self._source_root, topdown=True):

                dirleaf = dirpath[sroot_path_len:].lstrip(os.sep)

                # Prune the excluded directories in place, so that 'os.walk' does not descend into
                # them.  The names are compared exactly, a directory is not excluded because its
                # name or its path starts with an excluded name.
                is_top_level = dirleaf == ""

                kept_dirnames = []
                for dname in dirnames:
                    if self._is_excluded_directory(dname, is_top_level):
                        logger.info(f"Skipping excluded leaf directory {os.path.join(dirleaf, dname)}.")
                    else:
                        kept_dirnames.append(dname)
                dirnames[:] = kept_dirnames

                for fname in filenames:

                    filefull = os.path.join(dirpath, fname)
                    
                    afile = fname
                    if dirleaf != "":
                        afile = os.path.join(dirleaf, fname)

                    # The excluded file names are excluded in every directory of the tree
                    if fname in self.EXCLUDE_FILE_LEAFS:
                        logger.info(f"Skipping excluded file leaf {afile}.")
                        continue

                    if any(fnmatch.fnmatch(fname, expat) for expat in self.EXCLUDE_FILENAME_MATCHES):
                        logger.info(f"Skipping file with excluded match pattern {afile}.")
                        continue

                    zf.write(filefull, afile)

        with open(zipfilename, mode='rb') as zf_read:
            sha256_digest = hashlib.sha256(zf_read.read()).hexdigest()
        with open(digestfilename, mode='w+') as df:
            df.write(sha256_digest)

        return
    
    def deploy_zip_package_via_ssh(self, session: ISystemContext, package_name: str, package_env: Dict[str, str], destination: str,
                                   force_update: bool = False):
        """
            Deploys a previously created zip package over an SSH session and prepares the remote environment.

            :param session: System context used for remote execution.
            :param package_name: Name of the package archive to deploy.
            :param package_env: Environment variables to write into the remote environment file.
            :param destination: Destination directory on the remote host.
            :param force_update: Force overwrite of any existing deployment.
        """

        package_name = package_name.strip()
        if not package_name.endswith(".zip"):
            package_name = f"{package_name}.zip"

        destination = destination.strip()

        status, stdout, stderr = session.run_cmd('echo "$HOME"')
        if status != 0:
            errmsg = "Unable to obtain remote home directory for client."
            raise RuntimeError(errmsg)
        
        rmt_home = stdout.strip()

        # Only a leading '~' stands for the remote home directory
        if destination == "~" or destination.startswith("~/"):
            destination = rmt_home + destination[1:]

        lcl_filename = os.path.join(self._cache_dir, package_name)

        # The remote paths are paths on a Linux host, so they are joined with 'posixpath'.  Every path
        # that is put into a command is quoted, so that it reaches the remote command as one argument
        # and nothing in it is interpreted by the remote shell.
        rmt_filename = posixpath.join(rmt_home, package_name)

        quoted_destination = shlex.quote(destination)
        quoted_rmt_filename = shlex.quote(rmt_filename)

        if force_update:
            rm_pkg_cmd = f"sudo rm -f {quoted_rmt_filename}"
            status, stdout, stderr = session.run_cmd(rm_pkg_cmd)
            if status != 0:
                errmsg = f"Unable to remove remote package. file={rmt_filename}."
                raise RuntimeError(errmsg)
            
            rm_source_cmd = f"sudo rm -fr {quoted_destination}"
            status, stdout, stderr = session.run_cmd(rm_source_cmd)
            if status != 0:
                errmsg = f"Unable to remove remote source directory. file={destination}."
                raise RuntimeError(errmsg)

        session.file_push(lcl_filename, rmt_filename)

        ensure_dest = f"mkdir -p {quoted_destination}"
        status, stdout, stderr = session.run_cmd(ensure_dest)
        if status != 0:
            errmsg = "Error attempting to create the destination directory."
            raise RuntimeError(errmsg)

        apt_update_cmd = f"sudo apt update"
        status, stdout, stderr = session.run_cmd(apt_update_cmd)
        if status != 0:
            errmsg = "Error attempting to the apt package list."
            raise RuntimeError(errmsg)

        ensure_cmd = f"apt list --installed | grep -E '^[b]uild-essential/[a-z]+'"
        status, stdout, stderr = session.run_cmd(ensure_cmd)
        if status != 0:
            # If the 'zip' package is not found, install it.
            install_cmd = "sudo DEBIAN_FRONTEND=noninteractive apt -yq install build-essential"
            status, stdout, stderr = session.run_cmd(install_cmd)
            if status != 0:
                errmsg = "Unable to install 'build-essential' apt package dependency."
                raise RuntimeError(errmsg)
            
        ensure_cmd = f"apt list --installed | grep -E '^[p]ython3-dev/[a-z]+'"
        status, stdout, stderr = session.run_cmd(ensure_cmd)
        if status != 0:
            # If the 'zip' package is not found, install it.
            install_cmd = "sudo DEBIAN_FRONTEND=noninteractive apt -yq install python3-dev"
            status, stdout, stderr = session.run_cmd(install_cmd)
            if status != 0:
                errmsg = "Unable to install 'python3-dev' apt package dependency."
                raise RuntimeError(errmsg)


        ensure_unzip_cmd = f"which unzip"
        status, stdout, stderr = session.run_cmd(ensure_unzip_cmd)
        if status != 0:
            # If the 'zip' package is not found, install it.
            install_zip_cmd = "sudo DEBIAN_FRONTEND=noninteractive apt -yq install zip"
            status, stdout, stderr = session.run_cmd(install_zip_cmd)
            if status != 0:
                errmsg = "Unable to install 'zip' apt package dependency."
                raise RuntimeError(errmsg)

        unzip_command = f"unzip -od {quoted_destination} {quoted_rmt_filename}"
        status, stdout, stderr = session.run_cmd(unzip_command)
        if status != 0:
            errmsg_lines = [
                "Unable to unzip the package archive on the remote client.",
                f"STDERR: {stderr}"
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise RuntimeError(errmsg)

        ensure_poetry_cmd = f"bash -l -c \" which poetry\""
        status, stdout, stderr = session.run_cmd(ensure_poetry_cmd)
        if status != 0:
            # If the 'zip' package is not found, install it.
            install_poetry_cmd = "bash -l -c \"curl -sSL https://install.python-poetry.org | python3 -\""
            status, stdout, stderr = session.run_cmd(install_poetry_cmd)
            if status != 0:
                errmsg = "Unable to install 'poetry' package manager."
                raise RuntimeError(errmsg)

        poetry_clr_cache_cmd = "bash -l -c \" poetry cache clear --no-interaction --all .\""
        status, stdout, stderr = session.run_cmd(poetry_clr_cache_cmd)
        if status != 0:
            errmsg_lines = [
                "Failed to clear the poetry cache.",
                f"STDERR: {stderr}"
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise RuntimeError(errmsg)
        
        # The command that the login shell runs is quoted as a whole, after the paths inside of it are quoted
        rehome_script = posixpath.join(destination, "repository-setup", "rehome-repository")
        rehome_inner_command = f"cd {quoted_destination}; {shlex.quote(rehome_script)} --skip-workspaces"
        rehome_command = f"bash -l -c {shlex.quote(rehome_inner_command)}"
        status, stdout, stderr = session.run_cmd(rehome_command)
        if status != 0:
            errmsg_lines = [
                "Unable to rehome the remote repository.",
                f"STDERR: {stderr}"
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise RuntimeError(errmsg)

        setup_script = posixpath.join(destination, "development", "setup-environment")
        setup_inner_command = f"cd {quoted_destination}; EXTRA_POETRY_SETUP_FLAGS='--without dev' {shlex.quote(setup_script)} reset"
        setup_command = f"bash -l -c {shlex.quote(setup_inner_command)}"
        status, stdout, stderr = session.run_cmd(setup_command)
        if status != 0:
            errmsg_lines = [
                "Unable to setup the remote automation environment on the remote client.",
                f"STDERR: {stderr}"
            ]
            errmsg = os.linesep.join(errmsg_lines)
            raise RuntimeError(errmsg)
        
        lcl_env_fd, lcl_env_file = tempfile.mkstemp()
        os.close(lcl_env_fd)
        # The environment file is for a Linux host, so its lines end with a line feed on every platform
        with open(lcl_env_file, 'w+', newline="\n") as envf:
            for vname, vval in package_env.items():
                envf.write(f"{vname}={vval}\n")

        rmt_env_file = posixpath.join(destination, ".env")
        session.file_push(lcl_env_file, rmt_env_file)

        return

    def _is_excluded_directory(self, dirname: str, is_top_level: bool) -> bool:
        """
            Indicates if a directory of the source tree is left out of the package.  A directory is
            excluded when its name is one of the 'EXCLUDE_DIRECTORY_LEAFS'.  The names that start with
            a '.' are the directories of tools, such as '.git' and '.venv', and are excluded wherever
            they are in the tree.  The other names are only excluded at the top level of the tree,
            a package of the source that happens to have one of the names is still packaged.

            :param dirname: The name of the directory, without its path.
            :param is_top_level: Indicates if the directory is directly under the source root.

            :returns: ``True`` if the directory is left out of the package.
        """
        is_excluded = False

        if dirname in self.EXCLUDE_DIRECTORY_LEAFS:
            if is_top_level or dirname.startswith("."):
                is_excluded = True

        return is_excluded

    def get_environment(self):
        """
            Gets the information from the .env file of the source package location.
        """
        
        environment = {}
        
        env_file = os.path.join(self._source_root, ".env")
        if os.path.exists(env_file):

            env_lines = None
            with open(env_file, 'r') as envf:
                env_lines = envf.readlines()

                for nxtline in env_lines:
                    nxtline = nxtline.strip()

                    if nxtline == "":
                        continue

                    if nxtline[0] == "#":
                        continue

                    if nxtline.find("=") > -1:
                        vname, vval = nxtline.split("=", maxsplit=1)

                        vname = vname.strip()
                        vval = vval.strip()

                        environment[vname] = vval

        return environment

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Declarative module install/uninstall manifests (scripts/*.json).

Phases:
  preinst.json / postinst.json / preuninst.json / postuninst.json

Allowlisted actions only. Paths constrained to APP_BIN / APP_ASSET / APP_STORAGE.

``apt`` / ``pip`` entries may be plain strings or objects
``{"pkg": "...", "requires": {"rpi_revision_encoding": "legacy"|"bitfield"}}``.
Pip objects may also declare allowlisted ``"pip_args": ["ignore-installed"]``
(applied to the whole ``pip install`` line for now).
Top-level allowlisted ``"apt_timeout": "default"|"long"`` raises the apt
command ceiling (large stacks e.g. GStreamer on slow ARM).
Plain strings are always applied; object entries are filtered by device facts.

Phase modes:
  - ``preinst`` / ``preuninst`` / ``postuninst`` → uninstall (apt purge / pip uninstall)
  - ``postinst`` → install (apt/pip install, bin, chmod)
"""

from __future__ import annotations

import json
import logging
import os
import stat
import zipfile
from typing import Any

from cleep.libs.internals.console import Console
from cleep.libs.internals.tools import (
    get_rpi_revision_encoding,
    match_install_requires,
    raspberry_pi_infos,
)

SUPPORTED_VERSION = 1

# Apt pulls can exceed 10 minutes on ARM/CI (e.g. full GStreamer plugin set).
# Legacy postinst.sh used EndlessConsole with no kill; keep a high ceiling instead.
# Manifest may opt into "long" via top-level apt_timeout (allowlisted names only).
APT_COMMAND_TIMEOUT = 3600
APT_COMMAND_TIMEOUT_LONG = 7200
PIP_COMMAND_TIMEOUT = 1800

ALLOWED_APT_TIMEOUTS = {
    "default": APT_COMMAND_TIMEOUT,
    "long": APT_COMMAND_TIMEOUT_LONG,
}

PHASE_PREINST = "preinst"
PHASE_POSTINST = "postinst"
PHASE_PREUNINST = "preuninst"
PHASE_POSTUNINST = "postuninst"
INSTALL_PHASES = frozenset({PHASE_PREINST, PHASE_POSTINST})
UNINSTALL_PHASES = frozenset({PHASE_PREUNINST, PHASE_POSTUNINST})
ALL_PHASES = INSTALL_PHASES | UNINSTALL_PHASES

MODE_INSTALL = "install"
MODE_UNINSTALL = "uninstall"

ROOT_BIN = "bin"
ROOT_ASSET = "asset"
ROOT_STORAGE = "storage"
ALLOWED_ROOTS = frozenset({ROOT_BIN, ROOT_ASSET, ROOT_STORAGE})

# Allowlisted install modes only (no setuid/setgid/sticky, no free octal).
_MODE_EXEC = stat.S_IRUSR | stat.S_IWUSR | stat.S_IXUSR | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH  # 0755
_MODE_READ = stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH  # 0644
_MODE_PRIVATE = stat.S_IRUSR | stat.S_IWUSR  # 0600
ALLOWED_CHMOD_MODES = {
    "+x": _MODE_EXEC,
    "0755": _MODE_EXEC,
    "755": _MODE_EXEC,
    "+r": _MODE_READ,
    "0644": _MODE_READ,
    "644": _MODE_READ,
    "0600": _MODE_PRIVATE,
    "600": _MODE_PRIVATE,
}

# Symbolic names only → fixed argv tokens (no free-form pip flags).
ALLOWED_PIP_ARGS = {
    "ignore-installed": "--ignore-installed",
}


class InstallManifestError(Exception):
    """Invalid manifest or failed action."""

    def __init__(self, message, stdout=None, stderr=None, returncode=None):
        """
        Args:
            message (str): error message
            stdout (list): optional console stdout lines
            stderr (list): optional console stderr lines
            returncode (int): optional command return code
        """
        super().__init__(message)
        self.stdout = list(stdout or [])
        self.stderr = list(stderr or [])
        self.returncode = returncode


class InstallManifest:
    """
    Load and execute a phase JSON manifest.
    """

    def __init__(
        self,
        module_name: str,
        app_paths: dict[str, str],
        cleep_filesystem,
        logger: logging.Logger | None = None,
    ):
        """
        Args:
            module_name (str): module name
            app_paths (dict): APP_STORAGE_PATH / APP_TMP_PATH / APP_ASSET_PATH / APP_BIN_PATH
            cleep_filesystem: CleepFilesystem instance
            logger: optional logger
        """
        self.module_name = module_name
        self.app_paths = app_paths
        self.cleep_filesystem = cleep_filesystem
        self.logger = logger or logging.getLogger(self.__class__.__name__)
        self._root_map = {
            ROOT_BIN: app_paths["APP_BIN_PATH"],
            ROOT_ASSET: app_paths["APP_ASSET_PATH"],
            ROOT_STORAGE: app_paths["APP_STORAGE_PATH"],
        }

    @staticmethod
    def phase_filename(phase: str) -> str:
        """
        Return ``<phase>.json`` filename for a phase name.
        """
        if phase not in ALL_PHASES:
            raise InstallManifestError('Invalid phase "%s"' % phase)
        return "%s.json" % phase

    @staticmethod
    def phase_mode(phase: str) -> str:
        """
        Return install vs uninstall action mode for a phase.

        ``preinst`` only removes packages (conflict swap before install).
        ``postinst`` installs. Uninstall phases remove.
        """
        if phase not in ALL_PHASES:
            raise InstallManifestError('Invalid phase "%s"' % phase)
        if phase == PHASE_POSTINST:
            return MODE_INSTALL
        return MODE_UNINSTALL

    @staticmethod
    def phase_path(base_dir: str, phase: str, in_scripts: bool = True) -> str:
        """
        Return path to a phase manifest.

        Args:
            base_dir: package extract root or ``PATH_INSTALL/<module>``
            phase: preinst / postinst / preuninst / postuninst
            in_scripts: True → ``base_dir/scripts/<phase>.json`` (package tree);
                False → ``base_dir/<phase>.json`` (install backup dir)
        """
        filename = InstallManifest.phase_filename(phase)
        if in_scripts:
            return os.path.join(base_dir, "scripts", filename)
        return os.path.join(base_dir, filename)

    @staticmethod
    def load(path: str) -> dict[str, Any]:
        """Load and validate manifest JSON."""
        with open(path, "r", encoding="utf-8") as fd:
            data = json.load(fd)
        if not isinstance(data, dict):
            raise InstallManifestError("manifest must be an object")
        version = data.get("version")
        if version != SUPPORTED_VERSION:
            raise InstallManifestError("Unsupported manifest version %s (expected %s)" % (version, SUPPORTED_VERSION))
        return data

    def run(self, data: dict[str, Any], mode: str = MODE_INSTALL) -> None:
        """
        Execute declared actions.

        Args:
            data: loaded manifest
            mode: ``install`` (apt install / pip install / bin / chmod) or
                  ``uninstall`` (apt purge / pip uninstall only)
        """
        if mode not in (MODE_INSTALL, MODE_UNINSTALL):
            raise InstallManifestError('Invalid manifest mode "%s"' % mode)
        if data.get("services") is not None:
            raise InstallManifestError('"services" is not supported ' "(manage systemd units in the app module)")
        if data.get("pip_wheels") is not None:
            raise InstallManifestError('"pip_wheels" is not supported; put package specs or wheel ' 'URLs in ordered "pip" list')

        context = self._device_requires_context()
        apt_timeout = self._resolve_apt_timeout(data.get("apt_timeout"))
        if mode == MODE_UNINSTALL:
            if data.get("bin") is not None or data.get("chmod") is not None:
                raise InstallManifestError('uninstall manifests must not declare "bin" or "chmod"')
            # missing_ok: preinst on a fresh device may remove packages that are absent
            apt_pkgs, _pip_args = self._select_packages(data.get("apt") or [], context, "apt")
            pip_pkgs, _pip_args = self._select_packages(data.get("pip") or [], context, "pip")
            self._run_apt_purge(apt_pkgs, missing_ok=True, timeout=apt_timeout)
            self._run_pip_uninstall(pip_pkgs, missing_ok=True)
            return

        apt_pkgs, _pip_args = self._select_packages(data.get("apt") or [], context, "apt")
        pip_pkgs, pip_args = self._select_packages(data.get("pip") or [], context, "pip")
        self._run_apt_install(apt_pkgs, timeout=apt_timeout)
        self._run_pip_install(pip_pkgs, pip_args=pip_args)
        self._run_bin_entries(data.get("bin") or [])
        self._run_chmod(data.get("chmod") or {})

    @staticmethod
    def _device_requires_context() -> dict[str, Any]:
        """
        Collect device facts used to evaluate package ``requires`` blocks.
        """
        revision = None
        encoding = None
        try:
            revision = raspberry_pi_infos().get("revision")
            encoding = get_rpi_revision_encoding(revision)
        except Exception:
            encoding = get_rpi_revision_encoding(None)
        return {
            "revision": revision,
            "rpi_revision_encoding": encoding,
        }

    @staticmethod
    def _resolve_apt_timeout(raw: Any) -> int:
        """
        Map allowlisted apt_timeout name to seconds (default when omitted).
        """
        if raw is None:
            return ALLOWED_APT_TIMEOUTS["default"]
        if not isinstance(raw, str) or raw not in ALLOWED_APT_TIMEOUTS:
            allowed = ", ".join(sorted(ALLOWED_APT_TIMEOUTS))
            raise InstallManifestError("Unsupported apt_timeout %r (allowed: %s)" % (raw, allowed))
        return ALLOWED_APT_TIMEOUTS[raw]

    @staticmethod
    def _resolve_pip_args(raw: Any) -> list[str]:
        """
        Map allowlisted symbolic pip_args names to fixed argv tokens.
        """
        if not isinstance(raw, list):
            raise InstallManifestError('"pip_args" must be a list of allowlisted names')
        resolved = []
        seen = set()
        for name in raw:
            if not isinstance(name, str) or name not in ALLOWED_PIP_ARGS:
                allowed = ", ".join(sorted(ALLOWED_PIP_ARGS))
                raise InstallManifestError("Unsupported pip_args entry %r (allowed: %s)" % (name, allowed))
            flag = ALLOWED_PIP_ARGS[name]
            if flag not in seen:
                seen.add(flag)
                resolved.append(flag)
        return resolved

    def _select_packages(self, packages: list, context: dict[str, Any], field: str) -> tuple[list[str], list[str]]:
        """
        Resolve apt/pip entries to package strings matching the device.

        Each entry may be a string (always installed) or an object::

            {"pkg": "rpi-lgpio", "requires": {"rpi_revision_encoding": "bitfield"}}
            {"pkg": "RPi.GPIO==0.7.1", "pip_args": ["ignore-installed"]}

        Returns:
            (package_specs, pip_argv_extras) — extras are allowlisted flags collected
            from selected pip entries (applied to the whole install line for now).
        """
        if not isinstance(packages, list):
            raise InstallManifestError('"%s" must be a list' % field)

        selected = []
        pip_args: list[str] = []
        pip_args_seen = set()
        for entry in packages:
            if isinstance(entry, str):
                if not entry.strip():
                    raise InstallManifestError("Invalid %s entry: %s" % (field, entry))
                selected.append(entry)
                continue

            if not isinstance(entry, dict):
                raise InstallManifestError("Invalid %s entry: %s" % (field, entry))
            pkg = entry.get("pkg")
            if not isinstance(pkg, str) or not pkg.strip():
                raise InstallManifestError('Invalid %s object entry: missing "pkg"' % field)

            entry_pip_args: list[str] = []
            if entry.get("pip_args") is not None:
                if field != "pip":
                    raise InstallManifestError('"pip_args" is only valid on pip entries')
                entry_pip_args = self._resolve_pip_args(entry.get("pip_args"))

            requires = entry.get("requires")
            if requires is None:
                matched = True
            else:
                try:
                    matched = match_install_requires(requires, context)
                except ValueError as error:
                    raise InstallManifestError(str(error)) from error

            if matched:
                selected.append(pkg)
                for flag in entry_pip_args:
                    if flag not in pip_args_seen:
                        pip_args_seen.add(flag)
                        pip_args.append(flag)
            else:
                self.logger.info(
                    'Skipping %s package "%s" (requires=%s, device=%s)',
                    field,
                    pkg,
                    requires,
                    context,
                )
        return selected, pip_args

    def _resolve_under_root(self, root: str, rel_path: str) -> str:
        if root not in ALLOWED_ROOTS:
            raise InstallManifestError('Invalid root "%s"' % root)
        base = os.path.realpath(self._root_map[root])
        target = os.path.realpath(os.path.join(base, rel_path))
        prefix = base if base.endswith(os.sep) else base + os.sep
        if target != base and not target.startswith(prefix):
            raise InstallManifestError('Path escapes allowed root: "%s" (root=%s)' % (rel_path, root))
        return target

    @staticmethod
    def _fail_command(label: str, resp: dict) -> None:
        """
        Raise InstallManifestError with console stdout/stderr attached.

        Args:
            label (str): command label (e.g. apt-get install)
            resp (dict): Console.command result
        """
        stderr = resp.get("stderr") or []
        stdout = resp.get("stdout") or []
        detail = ""
        # Prefer stderr in the message so callers that only log str(exc) still see pip/apt output.
        tail = stderr or stdout
        if tail:
            detail = ": %s" % " | ".join(str(line) for line in tail[-8:])
        elif resp.get("killed") or resp.get("returncode") is None:
            detail = ": timed out (command killed)"
        raise InstallManifestError(
            "%s failed (rc=%s)%s" % (label, resp.get("returncode"), detail),
            stdout=stdout,
            stderr=stderr,
            returncode=resp.get("returncode"),
        )

    def _run_apt_install(self, packages: list, timeout: int = APT_COMMAND_TIMEOUT) -> None:
        if not packages:
            return
        packages = self._validate_package_list(packages, "apt")
        console = Console()
        self.logger.info("manifest apt install: %s (timeout=%ss)", packages, timeout)
        update = console.command(
            "DEBIAN_FRONTEND=noninteractive apt-get update",
            timeout=timeout,
        )
        if update["returncode"] != 0:
            self._fail_command("apt-get update", update)
        cmd = "DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends %s" % (" ".join(packages))
        resp = console.command(cmd, timeout=timeout)
        if resp["returncode"] != 0:
            self._fail_command("apt-get install", resp)

    def _run_apt_purge(self, packages: list, missing_ok: bool = False, timeout: int = APT_COMMAND_TIMEOUT) -> None:
        if not packages:
            return
        packages = self._validate_package_list(packages, "apt")
        console = Console()
        # One package per apt call: a missing name (e.g. python3-lgpio on Bullseye)
        # must not abort purge of packages that do exist (python3-rpi.gpio).
        self.logger.info("manifest apt purge: %s (timeout=%ss)", packages, timeout)
        for pkg in packages:
            cmd = "DEBIAN_FRONTEND=noninteractive apt-get purge -y %s" % pkg
            resp = console.command(cmd, timeout=timeout)
            if resp["returncode"] != 0:
                if missing_ok:
                    self.logger.info(
                        'apt-get purge "%s" returned rc=%s (ignored, missing_ok)',
                        pkg,
                        resp.get("returncode"),
                    )
                    continue
                self._fail_command("apt-get purge", resp)

    def _run_pip_install(self, packages: list, pip_args: list[str] | None = None) -> None:
        if not packages:
            return
        packages = self._validate_package_list(packages, "pip")
        console = Console()
        # List argv (no shell): specs like "pkg>=1,<2" must not hit shell redirects.
        # Extra flags come only from allowlisted manifest pip_args (never free-form).
        cmd = [
            "python3",
            "-m",
            "pip",
            "install",
            "--root-user-action=ignore",
        ]
        if pip_args:
            cmd.extend(pip_args)
        cmd.extend(packages)
        self.logger.info("manifest pip install: %s (args=%s)", packages, pip_args or [])
        resp = console.command(cmd, timeout=PIP_COMMAND_TIMEOUT)
        if resp["returncode"] != 0:
            self._fail_command("pip install", resp)

    def _run_pip_uninstall(self, packages: list, missing_ok: bool = False) -> None:
        if not packages:
            return
        packages = self._validate_package_list(packages, "pip")
        console = Console()
        self.logger.info("manifest pip uninstall: %s", packages)
        for pkg in packages:
            cmd = ["python3", "-m", "pip", "uninstall", "-y", pkg]
            resp = console.command(cmd, timeout=PIP_COMMAND_TIMEOUT)
            if resp["returncode"] != 0:
                if missing_ok:
                    self.logger.info(
                        'pip uninstall "%s" returned rc=%s (ignored, missing_ok)',
                        pkg,
                        resp.get("returncode"),
                    )
                    continue
                self._fail_command("pip uninstall", resp)

    @staticmethod
    def _validate_package_list(packages: list, field: str) -> list:
        """Validate an already-selected list of package name strings."""
        if not isinstance(packages, list):
            raise InstallManifestError('"%s" must be a list' % field)
        for pkg in packages:
            if not isinstance(pkg, str) or not pkg.strip():
                raise InstallManifestError("Invalid %s entry: %s" % (field, pkg))
        return packages

    def _run_bin_entries(self, entries: list) -> None:
        if not entries:
            return
        if not isinstance(entries, list):
            raise InstallManifestError('"bin" must be a list')
        for entry in entries:
            if not isinstance(entry, dict) or "src" not in entry:
                raise InstallManifestError("Invalid bin entry: %s" % entry)
            src = entry["src"]
            archive_path = self._resolve_under_root(ROOT_BIN, src)
            if entry.get("extract"):
                if not os.path.isfile(archive_path):
                    raise InstallManifestError('bin archive not found: "%s"' % archive_path)
                dest_dir = self._root_map[ROOT_BIN]
                self.logger.info("Extract %s into %s", archive_path, dest_dir)
                with zipfile.ZipFile(archive_path, "r") as zf:
                    for info in zf.infolist():
                        out = self._resolve_under_root(ROOT_BIN, info.filename)
                        if info.is_dir():
                            self.cleep_filesystem.mkdirs(out)
                            continue
                        self.cleep_filesystem.mkdirs(os.path.dirname(out))
                        with zf.open(info) as src_fd:
                            data = src_fd.read()
                        fd = self.cleep_filesystem.open(out, "wb")
                        try:
                            fd.write(data)
                        finally:
                            self.cleep_filesystem.close(fd)
                self.cleep_filesystem.rm(archive_path)
            if "chmod" in entry:
                raise InstallManifestError(
                    'bin entry must not contain "chmod"; use top-level ' '"chmod": {"bin": {"path": "+x"}}'
                )

    def _run_chmod(self, by_root: dict) -> None:
        if not by_root:
            return
        if not isinstance(by_root, dict):
            raise InstallManifestError('"chmod" must be an object keyed by root (bin/asset/storage)')
        for root, paths in by_root.items():
            if root not in ALLOWED_ROOTS:
                raise InstallManifestError('Invalid chmod root "%s"' % root)
            if not isinstance(paths, dict):
                raise InstallManifestError('"chmod.%s" must be an object of path -> mode' % root)
            for rel_path, mode in paths.items():
                if not isinstance(rel_path, str) or not rel_path.strip():
                    raise InstallManifestError("Invalid chmod path under %s: %s" % (root, rel_path))
                if not isinstance(mode, str):
                    raise InstallManifestError("Invalid chmod mode for %s/%s: %s" % (root, rel_path, mode))
                self._chmod_path(root, rel_path.strip(), mode)

    def _chmod_path(self, root: str, rel_path: str, mode: str) -> None:
        rel = rel_path[2:] if rel_path.startswith("./") else rel_path
        if not rel or rel.startswith("/") or rel.startswith("\\"):
            raise InstallManifestError('Invalid chmod path: "%s"' % rel_path)
        mode_key = str(mode)
        if mode_key not in ALLOWED_CHMOD_MODES:
            raise InstallManifestError(
                'Unsupported chmod mode "%s" (allowed: %s)' % (mode, ", ".join(sorted(ALLOWED_CHMOD_MODES)))
            )
        path = self._resolve_under_root(root, rel)
        if not os.path.exists(path):
            raise InstallManifestError('chmod target missing: "%s"' % path)
        if os.path.isdir(path):
            raise InstallManifestError('chmod target must be a file, not a directory: "%s"' % path)
        os.chmod(path, ALLOWED_CHMOD_MODES[mode_key])
        self.logger.info("chmod %s %s", mode_key, path)

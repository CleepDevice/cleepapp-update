#!/usr/bin/env python
# -*- coding: utf-8 -*-

# pylint: disable=attribute-defined-outside-init,protected-access
import json
import logging
import os
import tempfile
import unittest
import zipfile
from unittest.mock import Mock, patch

from backend.install.install_app_manifest import (
    MODE_INSTALL,
    MODE_UNINSTALL,
    PHASE_POSTINST,
    InstallManifest,
    InstallManifestError,
)


class InstallManifestTests(unittest.TestCase):
    def setUp(self):
        logging.basicConfig(level=logging.CRITICAL)
        self.tmp = tempfile.mkdtemp()
        self.bin_path = os.path.join(self.tmp, "bin")
        self.asset_path = os.path.join(self.tmp, "asset")
        self.storage_path = os.path.join(self.tmp, "storage")
        os.makedirs(self.bin_path)
        os.makedirs(self.asset_path)
        os.makedirs(self.storage_path)
        self.fs = Mock()
        self.fs.mkdirs = Mock(side_effect=lambda p: os.makedirs(p, exist_ok=True))
        self.fs.rm = Mock(side_effect=lambda p: os.remove(p) if os.path.exists(p) else None)

        def _open(path, mode, encoding=None):
            return open(path, mode)

        def _close(fd):
            fd.close()

        self.fs.open = _open
        self.fs.close = _close
        self.runner = InstallManifest(
            "ngrok",
            {
                "APP_BIN_PATH": self.bin_path,
                "APP_ASSET_PATH": self.asset_path,
                "APP_STORAGE_PATH": self.storage_path,
                "APP_TMP_PATH": os.path.join(self.tmp, "tmp"),
            },
            self.fs,
        )

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_load_rejects_bad_version(self):
        path = os.path.join(self.tmp, "postinst.json")
        with open(path, "w", encoding="utf-8") as fd:
            json.dump({"version": 99}, fd)
        with self.assertRaises(InstallManifestError):
            InstallManifest.load(path)

    def test_phase_path_scripts_and_flat(self):
        extract = os.path.join(self.tmp, "pkg")
        os.makedirs(os.path.join(extract, "scripts"))
        self.assertTrue(InstallManifest.phase_path(extract, PHASE_POSTINST).endswith("scripts/postinst.json"))
        backup = os.path.join(self.tmp, "install", "ngrok")
        os.makedirs(backup)
        self.assertEqual(
            InstallManifest.phase_path(backup, PHASE_POSTINST, in_scripts=False),
            os.path.join(backup, "postinst.json"),
        )

    def test_extract_bin_zip_and_chmod(self):
        zip_path = os.path.join(self.bin_path, "ngrok.zip")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("ngrok", b"#!/bin/sh\necho ok\n")
        self.runner.run(
            {
                "version": 1,
                "bin": [{"src": "ngrok.zip", "extract": True}],
                "chmod": {"bin": {"ngrok": "+x"}},
            },
            mode=MODE_INSTALL,
        )
        out = os.path.join(self.bin_path, "ngrok")
        self.assertTrue(os.path.isfile(out))
        self.assertFalse(os.path.exists(zip_path))
        self.assertTrue(os.access(out, os.X_OK))

    def test_chmod_multiple_paths(self):
        exe = os.path.join(self.bin_path, "tool")
        conf_dir = os.path.join(self.bin_path, "conf")
        os.makedirs(conf_dir)
        conf = os.path.join(conf_dir, "tool.conf")
        with open(exe, "w", encoding="utf-8") as fd:
            fd.write("#!/bin/sh\n")
        with open(conf, "w", encoding="utf-8") as fd:
            fd.write("key=value\n")
        os.chmod(exe, 0o644)
        os.chmod(conf, 0o600)
        self.runner.run(
            {
                "version": 1,
                "chmod": {
                    "bin": {
                        "./tool": "+x",
                        "conf/tool.conf": "+r",
                    }
                },
            }
        )
        self.assertTrue(os.access(exe, os.X_OK))
        self.assertEqual(os.stat(conf).st_mode & 0o777, 0o644)

    def test_chmod_rejects_directory(self):
        os.makedirs(os.path.join(self.bin_path, "subdir"))
        with self.assertRaises(InstallManifestError):
            self.runner.run({"version": 1, "chmod": {"bin": {"subdir": "+x"}}})

    def test_chmod_rejects_unknown_mode(self):
        path = os.path.join(self.bin_path, "f")
        with open(path, "w", encoding="utf-8") as fd:
            fd.write("x")
        with self.assertRaises(InstallManifestError):
            self.runner.run({"version": 1, "chmod": {"bin": {"f": "0777"}}})

    def test_chmod_rejects_nested_in_bin(self):
        with self.assertRaises(InstallManifestError):
            self.runner.run(
                {
                    "version": 1,
                    "bin": [
                        {
                            "src": "ngrok.zip",
                            "extract": False,
                            "chmod": ["ngrok"],
                        }
                    ],
                }
            )

    def test_path_escape_rejected(self):
        with self.assertRaises(InstallManifestError):
            self.runner._resolve_under_root("bin", "../etc/passwd")

    def test_missing_archive_fails(self):
        with self.assertRaises(InstallManifestError):
            self.runner.run(
                {
                    "version": 1,
                    "bin": [{"src": "missing.zip", "extract": True}],
                }
            )

    def test_services_rejected(self):
        with self.assertRaises(InstallManifestError):
            self.runner.run(
                {
                    "version": 1,
                    "services": [{"unit": "ngrok.service", "action": "restart"}],
                }
            )

    def test_pip_wheels_rejected(self):
        with self.assertRaises(InstallManifestError):
            self.runner.run(
                {
                    "version": 1,
                    "pip_wheels": [{"url": "https://example.com/pkg.whl"}],
                }
            )

    @patch("backend.install.install_app_manifest.Console")
    def test_uninstall_apt_purge(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {
            "returncode": 0,
            "stdout": [],
            "stderr": [],
        }
        self.runner.run(
            {"version": 1, "apt": ["python3-gst-1.0"]},
            mode=MODE_UNINSTALL,
        )
        cmd = console.command.call_args[0][0]
        self.assertIn("apt-get purge", cmd)
        self.assertIn("python3-gst-1.0", cmd)

    @patch("backend.install.install_app_manifest.Console")
    def test_uninstall_apt_purge_one_package_at_a_time(self, console_cls):
        """Unknown apt names must not skip purge of packages that exist."""
        console = Mock()
        console_cls.return_value = console
        console.command.side_effect = [
            {"returncode": 0, "stdout": [], "stderr": []},
            {"returncode": 100, "stdout": [], "stderr": ["E: Unable to locate package"]},
            {"returncode": 100, "stdout": [], "stderr": ["E: Unable to locate package"]},
        ]
        self.runner.run(
            {
                "version": 1,
                "apt": ["python3-rpi.gpio", "python3-rpi-lgpio", "python3-lgpio"],
            },
            mode=MODE_UNINSTALL,
        )
        cmds = [call.args[0] for call in console.command.call_args_list]
        self.assertEqual(len(cmds), 3)
        self.assertIn("python3-rpi.gpio", cmds[0])
        self.assertNotIn("python3-lgpio", cmds[0])
        self.assertIn("python3-rpi-lgpio", cmds[1])
        self.assertIn("python3-lgpio", cmds[2])

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_install_uses_argv_list_for_version_ranges(self, console_cls):
        """Specs with < / > must not be joined into a shell string (redirects)."""
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {
            "returncode": 0,
            "stdout": [],
            "stderr": [],
        }
        spec = "pycountry-convert>=0.7.2,<0.8.0"
        self.runner.run(
            {"version": 1, "pip": [spec, "pytz==2024.1"]},
            mode=MODE_INSTALL,
        )
        cmd = console.command.call_args[0][0]
        self.assertIsInstance(cmd, list)
        self.assertEqual(
            cmd,
            [
                "python3",
                "-m",
                "pip",
                "install",
                "--root-user-action=ignore",
                spec,
                "pytz==2024.1",
            ],
        )

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_install_opt_in_ignore_installed_via_pip_args(self, console_cls):
        """Allowlisted pip_args apply to the whole pip install line."""
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {"returncode": 0, "stdout": [], "stderr": []}
        self.runner.run(
            {
                "version": 1,
                "pip": [
                    {"pkg": "RPi.GPIO==0.7.1", "pip_args": ["ignore-installed"]},
                    "pytz==2024.1",
                ],
            },
            mode=MODE_INSTALL,
        )
        cmd = console.command.call_args[0][0]
        self.assertEqual(
            cmd,
            [
                "python3",
                "-m",
                "pip",
                "install",
                "--root-user-action=ignore",
                "--ignore-installed",
                "RPi.GPIO==0.7.1",
                "pytz==2024.1",
            ],
        )

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_install_rejects_unknown_pip_args(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        with self.assertRaises(InstallManifestError) as ctx:
            self.runner.run(
                {
                    "version": 1,
                    "pip": [{"pkg": "x", "pip_args": ["force-reinstall"]}],
                },
                mode=MODE_INSTALL,
            )
        self.assertIn("Unsupported pip_args", str(ctx.exception))
        console.command.assert_not_called()

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_args_not_allowed_on_apt(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        with self.assertRaises(InstallManifestError) as ctx:
            self.runner.run(
                {
                    "version": 1,
                    "apt": [{"pkg": "python3-lgpio", "pip_args": ["ignore-installed"]}],
                },
                mode=MODE_INSTALL,
            )
        self.assertIn("only valid on pip", str(ctx.exception))
        console.command.assert_not_called()

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_install_timeout_mentions_killed(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {
            "returncode": None,
            "killed": True,
            "stdout": [],
            "stderr": [],
        }
        with self.assertRaises(InstallManifestError) as ctx:
            self.runner.run(
                {"version": 1, "pip": ["pyzmq"]},
                mode=MODE_INSTALL,
            )
        self.assertIn("timed out", str(ctx.exception))
        self.assertIn("rc=None", str(ctx.exception))

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_uninstall_uses_argv_list(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {
            "returncode": 0,
            "stdout": [],
            "stderr": [],
        }
        self.runner.run(
            {"version": 1, "pip": ["pytz"]},
            mode=MODE_UNINSTALL,
        )
        cmd = console.command.call_args[0][0]
        self.assertEqual(cmd, ["python3", "-m", "pip", "uninstall", "-y", "pytz"])

    @patch("backend.install.install_app_manifest.Console")
    def test_pip_uninstall_missing_ok(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {
            "returncode": 1,
            "stdout": [],
            "stderr": ["WARNING: Skipping pytz as it is not installed."],
        }
        # Must not raise: preinst may remove a package that is absent
        self.runner.run(
            {"version": 1, "pip": ["pytz"]},
            mode=MODE_UNINSTALL,
        )

    @patch("backend.install.install_app_manifest.Console")
    def test_apt_install_failure_keeps_console_output(self, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.side_effect = [
            {"returncode": 0, "stdout": ["Hit:1"], "stderr": []},
            {
                "returncode": 100,
                "stdout": ["Reading package lists..."],
                "stderr": ["E: Unable to locate package foo"],
            },
        ]
        with self.assertRaises(InstallManifestError) as cm:
            self.runner.run(
                {"version": 1, "apt": ["foo"]},
                mode=MODE_INSTALL,
            )
        self.assertEqual(cm.exception.returncode, 100)
        self.assertEqual(cm.exception.stdout, ["Reading package lists..."])
        self.assertEqual(cm.exception.stderr, ["E: Unable to locate package foo"])
        self.assertIn("apt-get install", str(cm.exception))

    @patch("backend.install.install_app_manifest.Console")
    def test_apt_timeout_default(self, console_cls):
        from backend.install.install_app_manifest import APT_COMMAND_TIMEOUT

        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {"returncode": 0, "stdout": [], "stderr": []}
        self.runner.run({"version": 1, "apt": ["foo"]}, mode=MODE_INSTALL)
        for call in console.command.call_args_list:
            self.assertEqual(call.kwargs.get("timeout"), APT_COMMAND_TIMEOUT)

    @patch("backend.install.install_app_manifest.Console")
    def test_apt_timeout_long(self, console_cls):
        from backend.install.install_app_manifest import APT_COMMAND_TIMEOUT_LONG

        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {"returncode": 0, "stdout": [], "stderr": []}
        self.runner.run(
            {"version": 1, "apt_timeout": "long", "apt": ["foo"]},
            mode=MODE_INSTALL,
        )
        for call in console.command.call_args_list:
            self.assertEqual(call.kwargs.get("timeout"), APT_COMMAND_TIMEOUT_LONG)

    def test_apt_timeout_rejects_unknown(self):
        with self.assertRaises(InstallManifestError) as ctx:
            self.runner.run(
                {"version": 1, "apt_timeout": "endless", "apt": ["foo"]},
                mode=MODE_INSTALL,
            )
        self.assertIn("Unsupported apt_timeout", str(ctx.exception))

    def test_uninstall_rejects_bin(self):
        with self.assertRaises(InstallManifestError):
            self.runner.run(
                {"version": 1, "bin": [{"src": "x.zip", "extract": True}]},
                mode=MODE_UNINSTALL,
            )

    def test_phase_mode(self):
        self.assertEqual(InstallManifest.phase_mode("postinst"), MODE_INSTALL)
        self.assertEqual(InstallManifest.phase_mode("preinst"), MODE_UNINSTALL)
        self.assertEqual(InstallManifest.phase_mode("preuninst"), MODE_UNINSTALL)
        self.assertEqual(InstallManifest.phase_mode("postuninst"), MODE_UNINSTALL)

    @patch("backend.install.install_app_manifest.Console")
    @patch("backend.install.install_app_manifest.get_rpi_revision_encoding", return_value="legacy")
    @patch(
        "backend.install.install_app_manifest.raspberry_pi_infos",
        return_value={"revision": "000e"},
    )
    def test_pip_requires_selects_legacy_only(self, _infos, _encoding, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {"returncode": 0, "stdout": [], "stderr": []}
        self.runner.run(
            {
                "version": 1,
                "pip": [
                    "uptime==3.3.0",
                    {"pkg": "RPi.GPIO==0.7.1", "requires": {"rpi_revision_encoding": "legacy"}},
                    {"pkg": "rpi-lgpio", "requires": {"rpi_revision_encoding": "bitfield"}},
                ],
            },
            mode=MODE_INSTALL,
        )
        cmd = console.command.call_args[0][0]
        self.assertEqual(
            cmd,
            [
                "python3",
                "-m",
                "pip",
                "install",
                "--root-user-action=ignore",
                "uptime==3.3.0",
                "RPi.GPIO==0.7.1",
            ],
        )

    @patch("backend.install.install_app_manifest.Console")
    @patch("backend.install.install_app_manifest.get_rpi_revision_encoding", return_value="bitfield")
    @patch(
        "backend.install.install_app_manifest.raspberry_pi_infos",
        return_value={"revision": "a02082"},
    )
    def test_pip_requires_selects_bitfield_only(self, _infos, _encoding, console_cls):
        console = Mock()
        console_cls.return_value = console
        console.command.return_value = {"returncode": 0, "stdout": [], "stderr": []}
        self.runner.run(
            {
                "version": 1,
                "apt": [
                    {"pkg": "python3-lgpio", "requires": {"rpi_revision_encoding": "bitfield"}},
                ],
                "pip": [
                    {"pkg": "RPi.GPIO==0.7.1", "requires": {"rpi_revision_encoding": "legacy"}},
                    {"pkg": "rpi-lgpio", "requires": {"rpi_revision_encoding": "bitfield"}},
                ],
            },
            mode=MODE_INSTALL,
        )
        cmds = [call.args[0] for call in console.command.call_args_list]
        apt_cmd = next(cmd for cmd in cmds if isinstance(cmd, str) and "apt-get install" in cmd)
        self.assertIn("python3-lgpio", apt_cmd)
        pip_cmd = next(cmd for cmd in cmds if isinstance(cmd, list) and "pip" in cmd)
        self.assertEqual(
            pip_cmd,
            [
                "python3",
                "-m",
                "pip",
                "install",
                "--root-user-action=ignore",
                "rpi-lgpio",
            ],
        )

    def test_pip_requires_unknown_key_fails(self):
        with (
            patch(
                "backend.install.install_app_manifest.raspberry_pi_infos",
                return_value={"revision": "a02082"},
            ),
            patch(
                "backend.install.install_app_manifest.get_rpi_revision_encoding",
                return_value="bitfield",
            ),
        ):
            with self.assertRaises(InstallManifestError):
                self.runner.run(
                    {
                        "version": 1,
                        "pip": [{"pkg": "x", "requires": {"not_a_key": "y"}}],
                    },
                    mode=MODE_INSTALL,
                )


if __name__ == "__main__":
    unittest.main()

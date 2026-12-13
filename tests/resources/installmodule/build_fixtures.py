#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Rebuild cleepmod_test_* functional-test archives (2026 InstallManifest format).

Run from repo root or this directory:
  python3 tests/resources/installmodule/build_fixtures.py
"""

from __future__ import annotations

import json
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))

MODULE_JSON = {
    "name": "test",
    "version": "1.0.0",
    "description": "Functional-test mini module",
    "author": "Cleep",
    "country": None,
    "price": 0,
    "tags": ["test"],
    "deps": [],
    "category": "APPLICATION",
    "urls": {"info": None, "bugs": None, "site": None, "help": None},
    "icon": "message-processing",
}

DESC_JSON = {
    "res": ["desc.json"],
    "config": {
        "html": ["test.directive.html"],
        "css": [],
        "js": ["test.service.js", "test.directive.js"],
    },
    "system": {"services": [], "widgets": {"html": [], "css": [], "js": []}},
    "icon": "message-processing",
}

TEST_PY = '''#!/usr/bin/env python
# -*- coding: utf-8 -*-

from cleep.core import CleepModule

__all__ = ["Test"]


class Test(CleepModule):
    """Minimal module for install/uninstall/update functional tests."""

    MODULE_AUTHOR = "Cleep"
    MODULE_VERSION = "1.0.0"
    MODULE_PRICE = 0
    MODULE_DEPS = []
    MODULE_DESCRIPTION = "Functional-test mini module"
    MODULE_TAGS = ["test"]
    MODULE_CATEGORY = "APPLICATION"
    MODULE_COUNTRY = None
    MODULE_URLINFO = None
    MODULE_URLHELP = None
    MODULE_URLSITE = None
    MODULE_URLBUGS = None

    def __init__(self, bootstrap, debug_enabled):
        CleepModule.__init__(self, bootstrap, debug_enabled)
'''

FRONTEND = {
    "frontend/js/modules/test/desc.json": json.dumps(DESC_JSON, indent=2) + "\n",
    "frontend/js/modules/test/test.directive.html": "<div>test</div>\n",
    "frontend/js/modules/test/test.directive.js": (
        "angular.module('cleep').directive('testDirective', function() { return {}; });\n"
    ),
    "frontend/js/modules/test/test.service.js": ("angular.module('cleep').service('testService', function() {}); \n"),
}

# Uninstall-mode phases reject bin/chmod → reliable InstallManifestError without apt/network.
KO_UNINSTALL_PHASE = {"version": 1, "bin": []}
# Install-mode failure: extract missing archive under APP_BIN.
KO_POSTINST = {"version": 1, "bin": [{"src": "missing-for-tf.zip", "extract": True}]}
OK_EMPTY = {"version": 1}
OK_POSTINST = {"version": 1, "chmod": {"bin": {"tf-marker": "+x"}}}


def _write_zip(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in sorted(files.items()):
            if isinstance(content, bytes):
                zf.writestr(name, content)
            else:
                zf.writestr(name, content.encode("utf-8"))


def _base_files(with_bin_marker=True):
    files = {
        "module.json": json.dumps(MODULE_JSON, indent=2) + "\n",
        "backend/modules/test/__init__.py": "",
        "backend/modules/test/test.py": TEST_PY,
    }
    files.update(FRONTEND)
    if with_bin_marker:
        files["bin/tf-marker"] = "#!/bin/sh\necho tf-ok\n"
    return files


def build_all():
    specs = {
        "cleepmod_test_1.0.0.ok.zip": {
            **_base_files(),
            "scripts/preinst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postinst.json": json.dumps(OK_POSTINST, indent=2) + "\n",
            "scripts/preuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
        },
        "cleepmod_test_1.0.0.noscript-ok.zip": _base_files(with_bin_marker=False),
        "cleepmod_test_1.0.0.preinst-ko.zip": {
            **_base_files(),
            "scripts/preinst.json": json.dumps(KO_UNINSTALL_PHASE, indent=2) + "\n",
            "scripts/postinst.json": json.dumps(OK_POSTINST, indent=2) + "\n",
            "scripts/preuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
        },
        "cleepmod_test_1.0.0.postinst-ko.zip": {
            **_base_files(),
            "scripts/preinst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postinst.json": json.dumps(KO_POSTINST, indent=2) + "\n",
            "scripts/preuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
        },
        "cleepmod_test_1.0.0.preuninst-ko.zip": {
            **_base_files(),
            "scripts/preinst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postinst.json": json.dumps(OK_POSTINST, indent=2) + "\n",
            "scripts/preuninst.json": json.dumps(KO_UNINSTALL_PHASE, indent=2) + "\n",
            "scripts/postuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
        },
        "cleepmod_test_1.0.0.postuninst-ko.zip": {
            **_base_files(),
            "scripts/preinst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postinst.json": json.dumps(OK_POSTINST, indent=2) + "\n",
            "scripts/preuninst.json": json.dumps(OK_EMPTY, indent=2) + "\n",
            "scripts/postuninst.json": json.dumps(KO_UNINSTALL_PHASE, indent=2) + "\n",
        },
    }

    for name, files in specs.items():
        out = os.path.join(HERE, name)
        _write_zip(out, files)
        print("wrote", out, "(%d entries)" % len(files))


if __name__ == "__main__":
    build_all()

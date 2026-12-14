# Changelog

## [2.0.2] - 2026-12-14

### Fixed

- InstallManifest: raise apt/pip command timeouts (3600s / 1800s). Legacy `postinst.sh` used `EndlessConsole` with no kill; 600s was too short for large apt pulls (e.g. GStreamer stack during audioplayer install on ARM CI).

### Added

- InstallManifest top-level allowlisted `apt_timeout`: `"default"` (3600s) or `"long"` (7200s) for heavy apt stacks on slow devices

## [2.0.1] - 2026-12-13

### Fixed

- InstallManifest: opt-in allowlisted `pip_args` on pip entries (e.g. `"pip_args": ["ignore-installed"]`) instead of a global `--ignore-installed` that forced full reinstall of numpy/scipy/pyzmq on every `modssync` (CI 10min timeout, `rc=None`)
- InstallManifest apt purge / pip uninstall run **one package at a time** when cleaning (missing Bookworm-only names no longer block purging `python3-rpi.gpio` on Bullseye)

## [2.0.0] - 2026-12-06

### Fixed

- Functional tests: typo `igore_errors` → `ignore_errors` in uninstall tearDown; add missing `task_factory` for InstallCleep TF; ship `tests/data/wiringpi.deb` and resolve it from the test file (not cwd `../../data`); fail fast when root is still RO after `enable_write` (stale PARTUUID)
- Functional tests: ship install fixtures under `tests/resources/` and serve them over localhost (no GitHub download)
- Functional tests: rebuild `cleepmod_test_*` archives for 2026 InstallManifest (`scripts/*.json`, `CleepModule`, bin chmod); assert `.json` backups + `tf-marker` instead of legacy shell scripts
- `InstallCleep`: unpack release `.zip` (`.deb` + optional `preinst.sh`/`postinst.sh`) before `apt-get`; fixes TF dry-run on extensionless download paths
- `InstallDeb`: pass absolute `.deb` paths to `apt-get` (no broken `./` prefix on `/tmp/...`)
- Functional tests: `test_uninstall_ko_remove` uses unreadable install log (missing log is now treated as local uninstall); fix `UpdateModule` TF constructor arity
- Functional tests: `test_uninstall_ko_remove` installs `ok` fixture and replaces install log with a directory (root ignores chmod); `InstallCleep` runs zip shell scripts like legacy core (`EndlessConsole` on script path)

### Changed

- Mark install functional test classes with `@pytest.mark.functional` (opt-in via `modtests --functional` / `CLEEP_FUNCTIONAL_TESTS`)
- `update.module.firmware` emits `version` (preferred) and keeps `firmware_version` / `requires_bootsel` as legacy aliases for older Desktop; `requires_bootsel` is inferred from `kind` when missing
- Market `compatible` also evaluates `board_requires` against the device Raspberry Pi revision
- Drop dead `prescript`/`postscript` keys from install/uninstall status API (phase JSON only)
- Capture apt/pip console stdout/stderr on phase failure into process status / failure log (and Sentry extra)
- Rename `installmodule.py` → `install_app.py`, `install_manifest.py` → `install_app_manifest.py`
- Tests: migrate from unittest to pytest
- Add lock to avoid concurrency issues (for example simultaneous install and update)
- Implement progress during cleep update
- FS check before install
- Better error message

### Added

- InstallManifest apt/pip entries may be objects `{pkg, requires}` (e.g. `rpi_revision_encoding`: `legacy`|`bitfield`); plain strings stay unconditional
- `preinst` runs in uninstall mode (purge/uninstall only); `postinst` remains install — enables conflict package swap on upgrade
- Market/install honor `board_requires` from module.json (include list or `!id` excludes)
- Install `firmwares/` zip+manifest pairs under `APP_FIRMWARE_PATH` and broadcast `update.module.firmware` (propagated) after successful install/update
- Declarative phase manifests `scripts/{pre,post}{inst,uninst}.json` (apt/pip/bin/chmod) only — no shell install scripts
- Use `CleepModule.app_paths_for()` for APP_* dirs (single source of truth in core)
- Implement OS update based on cleep-os playbooks and dry-run
- Allow sending OS update report to Cleep team if enabled by user
- General update/install improvements
- Move install/update stuff from core to update app

### Fixed

- Tests: declare `responses` in `tests/requirements.txt` so `test_cleepgithub` collects under CI `cimodinstall`
- `installcleep`: drop excess `# pragma: no cover` (limit 1/150 lines) and cover download callback + unexpected-error status mapping
- Docs: `get_market` / `get_installable_modules` return dict shapes; `get_os_upgrade_logs` dry_run optional + Defaults to False
- OS dry-run analysis: silence pylint E1130 on freed-disk path (`-needed` after None guard) so `modbuild` / code quality passes
- InstallManifest pip/uninstall: pass argv as a list (no shell) so version ranges like `pkg>=1,<2` are not eaten by shell redirects
- Local apps: `local` comes from inventory (not in on-disk market); uninstall without install log succeeds as local
- Applications updates list not refreshing after Check updates
- App update/install/uninstall failure always clears `processing` state
- Reject update/uninstall RPC while the same module is already processing
- Deep-link `?tab=logs&app=<name>` opens that application's last update log dialog
- If Cleep update enabled, never update applications
- Disabling auto update while updates were in progress will block later updates
- Send event to UI to say action is terminated
- Update application that crashes create deadlock in queue
- Better circular dependency detection
- Do not trigger cleep restart while app uninstall failed
- Fix typo in message log
- Missing need_restart flag reset
- Progress bar can never reach 100%
- Fix invalid var in ui
- Properly clean downloaded files

## [1.4.1] - 2024-10-18

### Updated

- Add log during application installation during compat checks

## [1.4.0] - 2024-10-12

### Fixed

- Fix documentation

### Changed

- Migrate to Cleep components
- Update after core changes (TaskFactory)

## [1.3.0] - 2023-02-12

### Changed

- Use new core AppsSources lib to handle multi apps sources

## [1.2.4] - 2022-02-22

### Fixed

- Fix problem to install dependencies from package

## [1.2.3] - 2022-01-31

### Fixed

- Copy package file instead instead of moving it

## [1.2.2] - 2022-01-31

### Fixed

- Fix compatibility check

### Added

- Check if applciation is already up to date before updating it

## [1.2.1] - 2022-01-30

### Added

- Add option to check compatibility

## [1.2.0] - 2021-07-09

### Added

- Add way to install module from zip package (useful for CI)

### Fixed

- Fix bug during uninstall: single package files wasn't uninstalled
- Fix bug when restarting previous installation

## [1.1.2] - 2021-06-08

- Remove useless tools file (transient file to wait for cleep v0.0.27)

## [1.1.1] - 2021-05-24

- Fix fatal issue during module update

## [1.1.0] - 2021-05-19

- Do not send need restart event if no actions performed
- Fix Dependencies installation of locally installed apps (for dev)
- Introduce compat flag to handle core releases
- Properly install/uninstall library modules

## [1.0.3] - 2021-05-11

- Backend: send need restart event after install/unsinstall/update
- Backend: add improvement to send end of process when really terminated
- Frontend: improve UI layout
- Frontend: fix cleep update displayed info after refresh

## [1.0.2] - 2021-05-04

- Frontend: fix typo
- Frontend: fix small layout issue
- Backend: fix final process status that was not properly sent
- Improve code quality and confidence

## [1.0.1] - 2021-04-11

- Fix tests
- Remove logging forced to TRACE

## [1.0.0] - 2020-12-13

- First release

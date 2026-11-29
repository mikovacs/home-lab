# Development

The installer and controller use Python's standard library. Bash handles the public entrypoint and Debian package installation. Each application module has its own Compose file under `stacks/`.

Keep host settings, credentials and application state outside the checkout. Use temporary directories and fake device/account/API boundaries for automated tests. Do not deploy to a real host or change provider accounts as part of validation.

## Required checks

Install Python 3, Docker with the Compose plugin, Make, ShellCheck, shfmt and yamllint. From the repository root, run:

```sh
make validate
make test
shellcheck install.sh scripts/*.sh
shfmt -d -i 2 -ci install.sh scripts/*.sh
yamllint .
python3 tests/check_docs.py
```

Compose validation needs the CLI but no running daemon or host secrets. The Python tests use temporary files and mocked external boundaries. They cover release extraction, the connected installation flow, storage controls, provisioning and recovery failures.

## Optional Docker tests

These tests require a running Docker daemon and can download the pinned images:

```sh
python3 tests/runtime_routes.py
python3 tests/runtime_storage.py
python3 tests/runtime_bind_refresh.py
python3 tests/runtime_authentik_hash.py
python3 tests/runtime_media_init.py
python3 tests/runtime_media_connections.py
python3 tests/runtime_jellyfin.py
python3 tests/runtime_jellyfin_onboarding.py
python3 tests/runtime_files_onboarding.py
python3 tests/runtime_restore.py
```

They use disposable projects and temporary files, then remove their own resources. They check proxy routing with stub origins, refusal to start on invalid/missing storage, container bind refresh after source replacement, Authentik password hashing before PostgreSQL exists, and LinuxServer PID 1/HTTP startup with disposable state. They do not use real media, credentials or provider accounts, and do not replace the [installation checks](installation-checks.md) on the server.

The routing test also checks Docker DNS resolution of the identity hostname and local HTTPS reachability before and after remote access is disabled. It uses a stub identity origin and an unverified test certificate, so it does not validate real OIDC flows or production certificate trust.

The media startup test uses the Docker daemon's native architecture, no external network and tmpfs application state. Run it on the target architecture when validating that platform; emulation is not proof of target-host compatibility. The Jellyfin test checks non-root startup, read-only media and clean shutdown with disposable state.

See [adding a service](adding-services.md) for implementation requirements and [releases](releases.md) for packaging. CI validates and packages; it never deploys.

The restore runtime test imports a generated one-table SQL fixture into a network-isolated, memory-backed PostgreSQL container and checks successful password authentication plus rejection of an incorrect password. It uses the repository image pin and no real backup, media mount or host credentials. It does not prove production backup recoverability.


## Native onboarding adapters

`media_integrations.py` reconciles native provider schemas/test endpoints and targeted Prowlarr application updates. `library_import.py` registers only an explicitly mapped existing title with monitoring/search disabled. `app_configuration.py` preserves Bazarr profiles and Jellyfin user overrides. `native_oidc.py` uses protected pending credentials and exact restricted providers; `webui_setup.py` uses the persistent native OAuth admin API. `ai_setup.py`, `beszel_agent.py`, `acceleration.py` and `tailscale_setup.py` keep host/model operations behind explicit installer actions.

`radarr_oidc.py` applies required native OIDC only after single-proxy trust and container-side TLS discovery, retaining a private recovery snapshot. `files_setup.py` handles first-owner bootstrap, cleanup and targeted source scopes. `jellyfin_setup.py` handles native owner/library/viewer/network onboarding.

`kuma_setup.py` is explicitly version-bound to the pinned Socket.IO protocol. Its Node client runs inside the existing Kuma image; the host installer still uses only Python's standard library. Review schemas and behavioral changes before changing the corresponding image versions. Unit tests use fake native APIs and temporary files; they must never send provider requests, download models or mutate host services.

Optional local Docker Desktop runtime check: `python3 -B tests/runtime_kuma.py`. It requires the pinned Kuma image, creates a uniquely labelled disposable container with no network, published ports or host data mounts, and removes it afterward. It exercises native login, monitor create/reuse and selective notification save/readback; email delivery is stubbed. This is additional protocol evidence, not production DNS, inbox, SSO or reboot acceptance.

The Jellyfin onboarding runtime test uses networkless disposable volumes and recreates the application after ambiguous native writes. It checks fresh owner setup, library reuse, restricted viewer creation, password-write recovery and rejection of an administrator-only storage-info request. Its RAM-backed volumes are held by a small keeper container; this simulates container recreation, not a host reboot. The FileBrowser onboarding runtime test uses disposable volumes, no host data or network, native owner/user creation, an interrupted scope write and actual allowed/denied directory reads.

`test_resume_process.py` runs media onboarding in separate child processes with file-backed fake APIs. It exits immediately after each of eight persisted category/root/provider writes, restarts from protected wizard/native state, then repeats once more to detect duplicate mutations. It also checks retained hardlinks and ensures configuration success never grants native verification or manual acceptance. Combined with `test_install_flow.py`, this covers source preparation through selected applications plus process-level native integration recovery; host package installation, real UUID devices, router/MFA and provider credentials remain mocked/manual acceptance boundaries.

`runtime_media_connections.py` starts only the pinned qBittorrent, Radarr, Sonarr and Prowlarr images on a Docker network with `internal: true`, no published ports and disposable named volumes. It configures test-only native credentials, reconciles categories/roots/download clients/application providers, recreates containers and checks matching state is reused. It has no indexers or real media, issues no searches/downloads and does not validate personal tracker connectivity. The private initial qBittorrent credential is confined to this disposable fixture; production first-password replacement remains manual.

Guided onboarding is defined in `onboarding_flow.py`; its manual procedures are executable documentation displayed by the installer from `manual-steps.md`. Tests require every catalog task to have a procedure and verify that interruption/cancellation cannot mark an adapter completed or grant application acceptance. Batch import tests inject a lost acknowledgement after native persistence and reconcile from a new plan. Subtitle tests check selected-only assignments, conflict refusal and absence of search endpoints. The Kuma runtime check additionally creates/reuses real native HTTP/DNS/TLS monitor definitions on a networkless container; it does not claim endpoint reachability or actual certificate/notification delivery.

A full host-installation acceptance run requires a disposable Debian 13 VM with its own pre-created ext4 test disks and console access. Formatting remains manual. Use no production DNS tokens, tracker accounts, secrets or media. Snapshot the prepared OS, install the source with external test configuration, interrupt/resume each phase, reboot the VM and verify systemd/UUID gates. Host/provider boundaries in the standard tests remain mocked; Docker recreation tests are not proof of a Debian boot. Do not report a VM drill as passed unless it was actually run.

Optional `python3 -B tests/runtime_family.py` pulls the pinned Family Hub images and tests health and non-root backend startup, then recreates only its application containers. It uses synthetic secrets, memory-backed database/backup state, isolated networks and no published ports. It also configures native OIDC through the real administrator API, tests a no-op rerun and verifies settings after recreation, with discovery stubbed. It removes its disposable project afterward; this does not prove real Authentik browser login, certificate validation, production recovery or host reboot acceptance.

Named Authentik users and explicit managed membership are reconciled by `identity_users.py` through installer **u**. Creation stays disabled until password setup succeeds; existing credentials and unrelated groups are retained. `mail_setup.py` writes private iCloud SMTP settings through **e**; Kuma SMTP uses the existing reviewed notification adapter. Optional Files media sources are selected by `FILES_MEDIA_READONLY` and require both UUID guards and systemd mount dependencies.

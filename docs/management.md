# Dashboard and file management

## Homepage

Open `https://home.DOMAIN` after the management stack is started. Homepage links to your applications and shows basic host resource information. Links to optional applications can remain visible while those applications are stopped.

Configuration is generated under `RUNTIME_ROOT/homepage`. `make render` regenerates it, so keep permanent nonsecret layout changes in the renderer. Homepage has no Docker socket and cannot read personal file contents.

Optional API widget examples are in `config/homepage/widgets.example.yaml`. Supply credentials through protected configuration, never Git. Widgets use internal service addresses and native API tokens; do not send them through browser SSO. A Jellyfin widget requires a protected native API key.

## FileBrowser Quantum

Open `https://files.DOMAIN` after the storage stack is started. Fresh wizard installations set `FILES_INSPECT_ONLY=true` in the host environment. The administrator can browse the installed Compose stack directory and the personal and shared directories through read-only binds. On existing installations the previous writable folder behavior continues. To adopt inspection mode, set the flag, render and redeploy storage. The slim image omits bundled document/video preview helpers.

For the first login:

1. During fresh storage deployment, enter the native recovery owner and hidden password in the installer. Existing native databases are retained without password reset.
2. Sign in through the browser with those credentials, save them in your password manager, then use **f > cleanup** to verify the owner and remove temporary bootstrap configuration.
3. Use **o > files** for native OIDC and **f > scopes** for an existing normal user. Grant read-only personal/shared access explicitly in inspection mode; new users receive no source by default.
4. Check allowed and denied folders, download and optional creation/modification with a harmless test file before remote access. The installer’s scoped policy disables deletion.

Follow the detailed [FileBrowser onboarding and cleanup procedure](storage.md#native-filebrowser-onboarding). If the instance predates this bootstrap workflow, keep its current credentials and use native recovery procedures; do not delete its database or regenerate an owner.

The normal sources are `DATA_ROOT/files` and `DATA_ROOT/shared`. The host root, application databases and secrets are not exposed. An optional read-only media source requires the guarded override described in [storage](storage.md). Native local login is the default; [Authentik OIDC](authentication.md) is optional.

Use LAN or private access for large transfers. Remote uploads through Cloudflare are subject to its request limits and proxy timeouts. FileBrowser-visible personal/shared files are **not included** in the application-state backup; arrange a separate backup for them if needed.

## Optional Dockge

Dockge is a private Docker administration interface, disabled by default through its Compose profile. It operates the same stack files and host environment as the installer. Docker socket access gives it full control over the host; enable it only for trusted administrators.

`make render` creates `RUNTIME_ROOT/dockge-stacks/homelab-<stack>` directory symlinks to the corresponding `REPO_ROOT/stacks/<stack>` directories. Dockge scans this read-only view so its names match the existing Compose projects. No project, container, volume or source directory is renamed, and `.env` still resolves to the selected host environment. Conflicting entries stop rendering and require manual review; they are never overwritten. See the [discovery decision](decisions/0001-dockge-discovery.md).

After updating a release that changes Dockge discovery, run `make render` with the installed host environment, then recreate Dockge using `--profile admin up -d --force-recreate --wait dockge` through the controller's `compose` helper. If `admin` is retained in `COMPOSE_PROFILES` in the host environment, an ordinary management deployment includes Dockge as well. Its existing admin account stays in `APPDATA_ROOT/dockge`. Refresh the UI and verify one `homelab-<stack>` entry per project.

Dockge 1.5.0 marks a whole stack `exited` if any container has exited. A one-shot `mount-guard` or `data-guard` that completed with exit code 0 therefore produces this label even when all application containers run. Inspect individual container states and the guard exit code before treating it as a failure. Never remove the guards to change this label. An unexpected nonzero exit is a failure and needs investigation.

The production source is mounted read-only. Make Compose changes in development, publish a reviewed release, then update through the installer. Dockge's normal file discovery does not enable optional overrides such as Jellyfin acceleration.

After a source release is replaced, recreate Dockge explicitly with its admin profile so its directory bind points to the new source. Keep `REPO_ROOT` and the stack paths consistent inside and outside the container. See [releases](releases.md) and [security](security.md).

For boot startup, retain the `admin` profile and enable `homelab-management.service` through installer step 11. Homepage and Dockge start only after the data mount passes verification. Dockge's Compose restart policy is `no`; its data-guard dependency and systemd startup replace unguarded Docker auto-restart.

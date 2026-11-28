# Integrating a service

Use this procedure for the entire application lifecycle. A Compose entry and dashboard link alone are not an integration. Repository work and mocked tests do not authorize deploying to a host or publishing an endpoint. Follow [repository guidance](../AGENTS.md) and preserve local changes.

## 1. Establish support and runtime requirements

1. Read the upstream installation, configuration, API, authentication, backup and upgrade documentation for the exact release. Review its license and required paid features; do not promise enterprise SSO in a free edition.
2. Select a maintained official or reputable image and explicit version tag supporting the target architecture. Update [image sources](images.md). Do not use floating tags or unreviewed install scripts.
3. Specify RAM, CPU, disk and optional device requirements. Add resource gates in `homelab.gates`, including opt-in for AI or expensive model downloads. Discover hardware before enabling acceleration; persist verified device/group settings in Compose and boot configuration.
4. Use the supported non-root UID/GID, read-only root, dropped capabilities and no-new-privileges where compatible. Document initialization exceptions. LinuxServer s6 images require `init: false`. Bound logs and give shutdown sufficient time for consistent state.

## 2. Preserve storage and credentials

1. Declare persistent configuration/data directories and identities in `homelab.APPS`; put disposable cache in runtime. Use long bind syntax with `create_host_path: false`. Never use startup to create a missing media mount.
2. Add mount/UUID checks and guard dependencies for every storage consumer, including optional profiles and acceleration overrides. Keep the shared `/data` parent for download/import hardlinks. Never format, move existing media, or recursively change permissions.
3. Declare file secrets in `STACK_SECRETS` and the relevant Compose definitions. Store secrets outside Git; protect directories with 0700 and files with 0600 or a documented narrow service-readable arrangement. Hidden input and stdin must replace secrets in argv, environment diagnostics and logs. Never evaluate host.env as shell code.
4. Document which credentials are retained in native application databases and therefore included in protected backups. Never put passwords in wizard evidence.

## 3. Design networking and authentication

1. Choose the narrowest networks needed for each connection. Document the internal hostname, port and native API credential for service-to-service calls. Do not route integrations through interactive ForwardAuth.
2. Databases and internal APIs have no published ports. Administrative access stays private; Docker socket authority is equivalent to host root. Use the restricted discovery proxy where appropriate.
3. Classify each route as LAN, Tailscale administration, explicitly allowlisted tunnel web access, or separately approved public ingress. Add renderer allowlist and source restrictions deliberately. A public listener must not expose other applications when the Host header changes.
4. Distinguish native OIDC from proxy ForwardAuth. Specify exact issuer/discovery URL, callback and logout URL, client type/scopes, signing requirements, allowed user/group policy and independent recovery login. Never resolve redirects with HTTP callbacks, wildcards or authentication bypasses.
5. Verify proxy trust for the pinned application version. Trust only the required proxy address; persist addressing and trust together. Verify local DNS and HTTPS discovery from inside the application container. Document unsupported dual-stack/custom network cases instead of silently trusting wider ranges.
6. Add the application to AdGuard's exact local rewrites, Authentik policies/outpost only if needed, and Homepage. Keep route publication separate from application selection.

## 4. Implement installation and adoption

1. Support empty appdata, resuming a partial install and existing native configuration. Bootstrap only when initialization is demonstrably absent; never reset an established owner or password. Remove temporary bootstrap secrets after the supported initial setup.
2. Use stable supported APIs/configuration for automation. Read and validate all targets before writing. Show a concrete plan, recognize matching objects as no-ops, reject ambiguous/conflicting objects, and re-read before and after writes. Use fixed authenticated endpoints, timeouts, bounded responses and no credential-bearing redirects. Retry by reconciliation, not duplicate creation.
3. Add stack membership, secrets, resource/dependency gates, optional profiles and installer selection. Save selection before a multi-stack deployment so interruption retains the intended work.
4. Register application-specific evidence and acceptance instructions in `onboarding.py`. Keep selected, configured, container-started, native-API-verified and manually-confirmed states distinct. A login page, running container or old session is not fresh authentication acceptance. Invalidate affected evidence after reconfiguration or failed checks.
5. Allow read-only adoption of existing managed stacks. Require manual confirmation of native settings and actual permissions; never ask operators to edit wizard.json with ad hoc scripts.
6. Provide numbered manual steps for personal accounts, MFA, devices and router changes, each with expected results and failure diagnosis. Add a stable section to [Manual procedures](manual-steps.md) and register the selected service's ordered tasks in `scripts/lib/onboarding_flow.py`. Test interruption, cancellation and reconciliation without promoting walkthrough progress to application acceptance. Resolve domain/IP/path examples from host configuration; do not embed an operator's private identifiers.

## 5. Complete boot, recovery and operations

1. Include optional profiles in persistent host configuration. Ensure systemd orders startup after network readiness, required mounts and native OIDC discovery where necessary. Extend mount guard stop coverage and its timeout budget.
2. Include appdata and required encryption keys in backups. Add quiescence or logical dumps for databases. Document staged restore to a new destination, isolated database import and SQLite integrity checks. Never restore over production as a test.
3. Add availability checks with intentional health endpoints, host metrics if relevant and notifications applied to the intended monitors. Test both failure and recovery delivery. Do not infer host monitoring from a running Beszel hub.
4. Describe upgrades with pre-change backups, schema compatibility and rollback into new staging state. Describe disabling/removing routes, profiles, units and credentials while retaining data by default. Image downgrade is not database rollback.
5. Update configuration, installation, application usage, security, backup/recovery and troubleshooting documentation as behavior requires. Do not replace current-use documentation with an audit report or changelog.

## 6. Verify the integration

Run all [required checks](development.md). Add mocked API and temporary-file regression tests for fresh initialization, no-op reruns, interruption, conflicting objects, permission/secret boundaries, failed probes, mount loss and prohibited publication. Validate Compose overrides as well as base files.

With separately authorized access, test fresh local login/logout, allowed and denied users, real application operations, integration calls, private/tunnel paths and any dedicated public listener. Recreate containers and reboot; repeat critical checks and verify monitoring. Keep personal MFA, external-network tests and production recovery acceptance explicit. Report unavailable verification honestly; mocked tests cannot prove a deployed application works.

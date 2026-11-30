# Yuvomi family organizer

Upstream specifies a minimum of 256 MB RAM and roughly 500 MB for the image, plus application data. The optional `family` stack runs one Yuvomi process with embedded SQLCipher, on the existing proxy network. Its internal health endpoint is `http://yuvomi:3000/health`. The web address is `https://yuvomi.kovacsek.net` when `DOMAIN=kovacsek.net`. Traefik terminates TLS and preserves the host and streaming connections. The application enforces household permissions on both local and tunnel connections. Local password authentication also works through the tunnel. Keep the service private if you require VPN-only recovery access.

## Changeover and deployment

1. On the existing release, record the release ID, selected routes and active units. Make and verify a Restic snapshot. Remove only `family` from the tunnel selection with installer step 10, retaining other selected routes. Stop the old family unit and take its Compose project down with the old definition. From that old checkout with the host environment selected, use `systemctl disable --now homelab-family.service` if enabled, then `docker compose --env-file "$HOMELAB_ENV_FILE" -f stacks/family/compose.yaml down`. Keep all volumes, `pinn-data`, `pinn-config`, the old credentials and the old release. No household or calendar import is performed.
2. On the installed new release select the existing host environment. Complete installer step 7 for AdGuard's exact rewrite and Authentik groups. The provider workflow reviews the current Traefik address if it has not yet been pinned. After saving a new pin, run `make deploy-infrastructure` with the selected host environment during a maintenance window. Ensure split DNS and trusted HTTPS for both hostnames from clients and the Docker host. Use **o → yuvomi** before deploying the family stack, select the existing Authentik signing key and review the callback and group. Retire the previous family proxy application/outpost assignment after the rollback window. Old DNS records can remain until manually reviewed.
3. Run from the installed source as root with the selected environment:

```sh
export HOMELAB_ENV_FILE=/etc/homelab/host.env
make prepare
make check-install STACK=family
make deploy-family
make status STACK=family
curl -fsS https://yuvomi.kovacsek.net/health
docker compose --env-file "$HOMELAB_ENV_FILE" -f stacks/family/compose.yaml exec -T yuvomi node -e "fetch('https://auth.kovacsek.net/application/o/yuvomi/.well-known/openid-configuration').then(async r => {if (!r.ok) process.exit(1); console.log((await r.json()).issuer)})"
```

4. Create the first local administrator immediately from the trusted LAN at `/setup`. Store the unique password offline and enable native 2FA for recovery. Keep the tunnel disabled until you have verified the household, local fallback, restart, backup and fresh allowed/denied sign-ins. Installer step 10 can then add `auth,yuvomi` alongside existing selections. Confirm the public address on mobile data. Systemd owns restarts via `homelab-family.service`.

## Identity and secrets

Installer **o** reconciles the Authentik application and confidential authorization-code provider with slug `yuvomi`, a signed ID token, stable subject, strict redirect URI `https://yuvomi.DOMAIN/api/v1/auth/oidc/callback` and scopes `openid profile email`. Yuvomi discovers `https://auth.DOMAIN/application/o/yuvomi/` and uses PKCE S256. Installer **u** grants `family-users` only to authorized members. Authentik performs configured MFA and enrolled WebAuthn/passkey challenges. Test with the actual authentication flow and device. Provider discovery is needed at SSO login. The local recovery login can start independently of discovery.

The installer saves the public `YUVOMI_OIDC_CLIENT_ID` in host.env and the credentials in protected `SECRETS_ROOT/yuvomi-oidc.json`. The UID 1000 process reads its mode-0600 `yuvomi-client-secret` via `OIDC_CLIENT_SECRET_FILE`. Compose sets the issuer, redirect, HTTPS base URL, secure cookies and trust for the single recorded proxy address. A fresh database generates its session and encryption keys in `/data/.secrets`. Retain this directory.

Create individual accounts under **Settings → Household → Family**. With `OIDC_ALLOW_SIGNUP=false`, a previously unknown identity cannot create an account at SSO login. Existing links use the subject. Automatic email linking requires a unique verified email on an eligible unlinked admin or SSO-only member. A password-bearing ordinary member links explicitly after authenticating locally under **Settings → Account → Single sign-on**. Authentik's default email mapping from 2025.10 sends `email_verified: false`. Use explicit linking with the default mapping. Keep trust for missing claims disabled. An explicit false claim prevents automatic linking. For members whose access must follow Authentik exclusively, switch their linked accounts to SSO-only in the household settings and test both login methods. Keep the separate recovery administrator password-enabled. Check native member permissions separately. When revoking access, also revoke application sessions and disable local credentials for that member.

## iPhone, iPad and iCloud

1. On iOS or iPadOS 16.4 or newer, open the HTTPS site in Safari, choose **Share → Add to Home Screen**, then open the installed web app. Sign in, enable notifications in Yuvomi and allow the system permission prompt. Test while the app is in the background. Web Push requires outbound push-service access and a routable VAPID contact, derived from the configured HTTPS base URL or sender. No inbound device port is required.
2. Each calendar owner creates an app-specific password in their Apple Account under **Sign-In and Security → App-Specific Passwords** with two-factor authentication enabled. Enter the Apple Account email, app-specific password and `https://caldav.icloud.com` in Yuvomi under **Settings → Modules → Calendar → Calendar sync**. Enter credentials only in the application. A Yuvomi administrator manages these connections. Use a distinct connection for each account. Select desired calendars, set default assignees, verify event visibility and grant write access to any shared calendar in iCloud. Test privacy from a second household account before importing private events.
3. Create a disposable event on the chosen writable calendar in Yuvomi. Verify it in Apple Calendar, edit it there, then wait for sync (default 15 minutes) and check Yuvomi. Test deletion on that disposable event. Repeat for the shared calendar using a second family member. Read-only subscriptions cannot support this write test. Upstream preserves existing remote alarms during edits but does not import them or export Yuvomi reminders. Modern iCloud Reminders are separate from calendar events.

## Backup, restore and rollback

Run `make backup` and `make backup-check` with the same host environment. The controller quiesces application writers before snapshotting appdata and secrets. Keep all four `yuvomi-*` appdata directories, including the encrypted database, WAL companions, uploads, documents, modules, backups and generated keys. Protect snapshots containing personal calendar credentials.

Choose a snapshot and a new staging destination below RUNTIME_ROOT/restore. From the installed release run:

```sh
make restore SNAPSHOT="$snapshot" TARGET="$new_stage"
python3 scripts/lib/restore_verify.py --target "$new_stage" --yuvomi
```

The verifier uses a disposable copy and the pinned image with networking disabled for the encrypted database integrity check. For functional acceptance start a separate private test project on copies of the staged directories, with isolated networking and no tunnel or production calendar access. Verify the local recovery login, household roles, a known calendar event and an uploaded document. Keep originals untouched.

To roll back, withdraw only the Yuvomi tunnel route, stop the family unit and take down the new family project without removing volumes. Keep the Yuvomi directories. Select the recorded old release and its matching host configuration through the normal release recovery procedure. Restore missing Pinn files from the pre-change snapshot into new staging first. Point the old stack at its retained Pinn state, redeploy locally and verify native data and the old group-gated proxy before restoring its tunnel route and unit. New Yuvomi changes do not transfer to Pinn.

See the [tagged installation and configuration guide](https://github.com/ulsklyc/yuvomi/blob/v2.97.0/docs/installation.md), [upstream release](https://github.com/ulsklyc/yuvomi/releases/tag/v2.97.0) and [staged recovery procedure](disaster-recovery.md).

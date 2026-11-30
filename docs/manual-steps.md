# Manual setup and acceptance procedures

Use the configured values from `host.env`; the installer's **w** walkthrough substitutes them when displaying these procedures. Never paste secrets into chat, command arguments or diagnostic screenshots. Keep tunnel/public publication disabled until native owners and access controls pass. Choose **back** to leave an installer form; reconnect with the same external configuration and repeat the unfinished operation. Matching state is reused; conflicting state requires review, not deletion.

The numbered steps below describe the intended UI operations. Third-party labels can change with a release; if the pinned UI does not expose a stated setting, stop and consult the application's linked repository guide rather than selecting a similarly named destructive action. A recorded manual check means you observed its result, not merely opened the screen.

## host Debian and existing storage

1. Follow [Debian installation](os-installation.md) with existing media disconnected. OS installation and preparing genuinely new disks are manual. Do not format a disk containing data to satisfy this guide.
2. Reconnect storage. Run installer **p**; compare model, serial, filesystem and UUID with your own disk inventory. Record them privately. Choose the existing administrator and compatible numeric media UID/GID in step 1.
3. Reserve `LAN_IP` for this server in the router's DHCP reservation page. Verify the selected interface actually owns that address. Do not enter a Docker bridge as the LAN interface.
4. Run steps 2–4. Review both UUIDs and mount targets before confirming storage. Expect UUID-backed mounts, preserved contents and newly prepared application directories, with no media ownership migration.
5. If a mount is missing, compare `lsblk -f` and `findmnt` with host.env. A mismatch, nonempty target or permission failure is a stop condition. Do not run fsck, format, move files or recursive chmod/chown as an installation workaround.
6. Keep console recovery and a second SSH session available. Do not proceed with applications until the mount checks pass.

## identity Local DNS, TLS and MFA

1. Complete installer credentials/foundation/identity steps. Use your Cloudflare zone and the narrowly scoped DNS token. Never post the token or full provider responses in diagnostics.
2. In the router's **LAN / DHCP server / DNS servers** settings, advertise only `LAN_IP`. This is distinct from the router's WAN/upstream DNS setting. Save, then renew one client's DHCP lease or reconnect its network.
3. On that client, verify its DNS server is `LAN_IP`. Resolve `auth.DOMAIN` and an application hostname; expect `LAN_IP`. Disable client private DNS/DoH temporarily for this diagnostic if it bypasses the local resolver.
4. Open `https://auth.DOMAIN`. A trusted certificate must match the hostname. A certificate warning is not acceptable; inspect DNS resolution, time, the DNS token's zone permission and Traefik ACME errors without copying tokens.
5. Sign in with the native identity owner. In the account's authenticator/security settings, enroll TOTP using your own authenticator, enter a current code to validate it, and retain recovery material offline. Verify automatic time synchronization on both devices if codes fail.
6. Create/use a normal test account with only its intended application group. In separate private sessions, verify an allowed application works and an administrator-only application is denied. Do not test denial using the owner account.
7. Sign out and repeat authentication with MFA. An existing browser session does not test enrollment enforcement. See [identity configuration and recovery](authentication.md) before changing policies or disabling any middleware.

## qbit qBittorrent native owner and seeding

1. Open `https://torrent.DOMAIN` locally, complete ForwardAuth/MFA and identify the separate qBittorrent login screen.
2. For a genuinely fresh instance, obtain the temporary password from the private qBittorrent container log on the server. Do not publish that log. If a password was already set, use it; restarting does not justify resetting it.
3. Sign in as the native administrator. Open **Tools > Options > Web UI**, change the authentication password to a unique stored password, and save. Keep Web UI authentication enabled and do not enable subnet/localhost bypasses as a fix.
4. Sign out and test the new password in a fresh session. Only then enter it into installer **m** through hidden input.
5. Run **m > preferences**. Review fixed port 6881, UPnP off, common `/data` paths and tracker-appropriate seeding limits. Unlimited seeding is the conservative default; an enabled threshold stops torrents, never deletes their data. Existing per-torrent policies are retained.
6. If existing torrents block a path change, inspect their current save paths in the native UI. Do not change automatic management or move data to make the wizard pass. Reconcile the existing layout separately.
7. Check connection status and tracker status on an existing authorized torrent. A working Web UI does not prove incoming peer connectivity. Do not open router ports until reviewing the intended peer-access policy.

Expected: fresh native login works and paths/seeding policy match the reviewed configuration. On 401/403, distinguish native credentials from Authentik credentials; check readiness and the configured port. Repeated failure is not permission to disable authentication.

## credentials Native API keys and temporary sessions

1. Radarr/Sonarr/Prowlarr: **Settings > General > Security > API Key** shows the native key. The installer reads their existing protected configuration directly; you normally do not need to copy it. Never substitute an Authentik token.
2. Bazarr: open **Settings > General**, locate its security/API-key setting and copy the native key into the installer's hidden prompt. Keep it in the application's protected settings; do not regenerate it just because an integration failed.
3. Jellyfin: sign in as the native owner, open **Dashboard > Advanced > API Keys**, create a specifically named installer key, and enter it through hidden input. Revoke it afterward if you do not need repeated maintenance. Account passwords and API keys are different credentials.
4. Authentik: use its administrator interface's token area to create/select a provisioning API token with the necessary administrator authority. Keep it private and revoke it after provisioning if no automated maintenance needs it. MFA codes are not API tokens.
5. Open WebUI: sign in as its native administrator. If the pinned account settings expose an API-key control usable by the admin endpoint, use that protected key. Otherwise, in browser developer tools, inspect **Network**, reload the admin page, choose a same-origin authenticated API request and copy only its Bearer token into the hidden installer prompt. Do not use “Copy as cURL”, export HAR, copy cookies or save the entire request. Close developer tools and sign out when done.
6. A 401 usually indicates wrong/expired native credentials; 403 can indicate insufficient native role. Confirm the account is the native administrator. Do not widen group access or disable ForwardAuth to repair a native key.

Expected: a read-only native API request succeeds without secrets appearing in shell arguments or logs. Session credentials expire; obtain a new one rather than editing wizard state.

## media Internal application connections

1. Verify qBittorrent's changed native password, mounted media and initialized Radarr/Sonarr/Prowlarr. Finish each application's required native authentication screen first.
2. Run **m > paths**, inspect the `movies`/`tv` categories and `/data/media/movies`, `/data/media/tv` roots, then approve only matching intended paths.
3. Run **m > connections**. Review `qbittorrent:8080`, `radarr:7878`, `sonarr:8989` and `prowlarr:9696`, and the different download categories. Do not replace these with public HTTPS/ForwardAuth URLs.
4. Approve native connection tests and missing-provider creation. Open Radarr/Sonarr **Settings > Download Clients**, select the existing qBittorrent entry and test it. Open Prowlarr **Settings > Apps** and test both destinations.
5. If a test fails, inspect the native host/port/category/key and container network membership. If a conflict is reported, compare the existing entry before changing it. Do not create a second equivalent provider to bypass a conflict.

Expected: each native Test succeeds, no duplicate providers, cleanup disabled and Prowlarr Add/Remove Only understood. This mode can propagate later indexer removals; it does not mean “never remove.”

## indexers Personal nCore authentication and synchronization

1. Sign in to your tracker directly and confirm your account works and its rules permit your intended use. Keep credentials, session cookies, passkeys and MFA codes private.
2. Open Prowlarr **Indexers > Add Indexer**, search for **nCore**, and inspect the installed definition. Use that definition's stated authentication method and exact site URL. Do not enter credentials into a lookalike definition or third-party service.
3. Fill only the fields the current definition requests. If it supports username/password, use your own account. If it explicitly requires a browser session cookie, obtain it from your authenticated tracker session locally; never export it to chat or place it in an installer manifest. Complete any personal MFA/CAPTCHA in the tracker browser session.
4. Select the required movie/TV categories and review rate limits. Click **Test** before **Save**. If authentication fails, verify account access, session expiry and the definition's instructions. Do not brute-force retries or disable tracker security.
5. In **Settings > Apps**, test both saved native application connections. Use **m > sync** for the reviewed applications. If synchronization is still pending, use **m > verify-sync**; do not repeatedly force global sync.
6. In Radarr and Sonarr **Settings > Indexers**, confirm the expected Prowlarr-managed entry exists and its Test succeeds. A tracker with only movie categories need not appear as a useful TV indexer.
7. Keep existing imported media unmonitored. Do not use Search All to test indexer connectivity. If a real download test is needed later, choose a separately authorized disposable item and review its destination and seeding policy.

Expected: personal indexer Test and both destination tests pass. Missing entries require category/app-tag/sync-log inspection, not new credentials or duplicate indexers.

## import Existing libraries without redownload

1. Inspect each existing title directory, its actual movie/year/edition or series/season identity, and a known media/download hardlink pair. Record inode/link counts without modifying media.
2. In Radarr/Sonarr, inspect **Settings > Profiles** and choose the existing quality-profile ID. Independently match the movie's TMDB ID or series' TVDB ID; a directory name is not sufficient evidence.
3. Use **l > single**, or prepare an external JSON manifest for **l > manifest**. Each entry contains `app`, exact container `path`, numeric `external_id` and numeric `profile`. Example: `[{"app":"radarr","path":"/data/media/movies/Reviewed title","external_id":42,"profile":1}]`. Replace every example with a verified real mapping. Keep the manifest outside the checkout.
4. Review every displayed title/year/path. The entire manifest is checked before the first write; conflicting IDs, duplicate paths, symlinks or missing directories stop it. Approve only if every mapping is correct.
5. After registration, open each title and inspect recognized files/episodes, unmonitored status and the download queue. No missing/upgrade search should have been requested. Native metadata refresh and file scanning can still occur.
6. If interrupted, keep the same manifest, reopen **l**, and rebuild the review. Matching already-registered entries are reused; only missing entries are added. Do not switch monitored state or edit paths concurrently.

Expected: existing files are recognized, no download/search queued, known hardlinks unchanged. Incorrect episode parsing needs a reviewed native import/mapping decision; the installer does not rename/reorganize the collection.

## bazarr Subtitle providers and language assignment

1. Enable the persistent `bazarr` profile and start media. Obtain its key using the credentials procedure, then run **c > bazarr** to test both native arr connections and create the Hungarian/English profile.
2. Open **Settings > Languages** and inspect `HomeLab Hungarian with English fallback`: Hungarian is preferred/cutoff, English is the fallback. Retain unrelated profiles.
3. Open **Settings > Providers**. Choose providers that actually list the languages/content you need. Read their account/usage requirements; create a personal account only when required. Enter credentials directly into the provider setting and use Test where offered. Do not enable every provider blindly.
4. Wait for the arr library synchronization. Select one disposable test title with a known file. Use **c > subtitles** with its exact native Radarr/Sonarr ID and chosen language-profile ID, or assign the profile in that title's native Bazarr editor. The installer refuses replacement of a different existing profile.
5. Review the assignment list before approval. Assignment recalculates missing subtitles and makes the selected titles eligible for existing scheduled searches. It does not explicitly launch a search, but it cannot prevent an already-enabled native scheduler from running.
6. On the test title, inspect existing/missing languages and perform one deliberate subtitle search. Choose the correct language and release/synchronization match. Verify the resulting subtitle path and playback timing. Test English fallback on a title with no suitable Hungarian result.
7. If providers fail, inspect account verification, quota/rate-limit responses and supported languages. If writes fail, inspect the exact movie-directory permissions and common `/data` mapping; do not recursively change ownership. If no subtitles appear, check profile assignment and whether the title/file was synchronized.

Expected: correct Hungarian preference, usable English fallback, intended subtitle destination and no unrelated media modifications. Bulk search remains a separate deliberate decision.

## jellyfin Native owner, libraries and viewers

1. Use **j > bootstrap**, retaining the same chosen owner name/password for retries. Existing protected owners are authenticated rather than reset.
2. Sign in at `https://jellyfin.DOMAIN`. Create a native administrator API key using the credentials procedure, then run **j > libraries**. Review exact existing paths. Registration does not request an initial scan or enable internet metadata providers.
3. In **Dashboard > Libraries**, review metadata language, country, enabled providers and scan options for each library. Keep media-side metadata/subtitle writes disabled with the read-only media bind. Start one deliberate library scan after reviewing these settings.
4. Use **j > new-viewer** for a new native viewer, choosing exact library IDs. For an existing account use **j > viewer**. Keep administration, deletion and downloads disabled; grant remote access only if actually intended.
5. Sign in as that viewer in a separate private session. Verify an allowed library works and an unassigned library is absent/inaccessible. Do not test viewer permissions with the owner token.
6. If setup was interrupted, repeat with the same credentials/choices. Keep any protected viewer `.pending` file until the installer completes verification. Do not remove the database or manually reset a partially created account.

Expected: owner/recovery login, restricted viewer and correct file discovery. Missing files require path/mount/permission and library-type checks, not moving the media.

## playback TV/tablet, LAN classification and transcoding

1. After **r** has pinned/recreated the actual proxy, run **j > network**. Review the real LAN CIDR and one trusted proxy; do not label all private/Docker/Tailscale ranges as LAN just to avoid remote limits.
2. Install a maintained Jellyfin client appropriate for your TV/tablet. Enter `https://jellyfin.DOMAIN` manually; UDP discovery/DLNA is not enabled. Sign in with a restricted native viewer, or use Jellyfin Quick Connect through that user's authenticated session.
3. Play one known compatible file locally. Open the client's playback information and the owner's active-session dashboard. Record Direct Play, Direct Stream/remux or Transcoding. Direct Play transfers the original; remux changes container; transcoding re-encodes video/audio as needed.
4. Test seeking, audio and subtitles. A subtitle burn-in requirement can trigger video transcoding even when the video codec itself is supported. Repeat with subtitles off to distinguish that cause.
5. Apply **c > jellyfin** with the intended per-stream limit, default 10 Mbps. Inspect user-specific nonzero overrides; they are retained. Two 10 Mbps streams can exceed 20 Mbps total with overhead.
6. If hardware acceleration is intended, use **c > acceleration** only with a detected verified render device. Then select the corresponding hardware method/codecs in **Dashboard > Playback > Transcoding**. Play a file that actually requires transcoding and inspect session/transcode diagnostics. A visible device does not prove every codec works.
7. For remote acceptance, turn Wi-Fi and VPN off on a mobile client, use the separately approved public route, and play a file above the configured bitrate. Check remote classification, output bitrate and transcode speed. Re-test local playback afterward.

If login fails only in the native client, check URL/TLS/DNS and native credentials; do not add ForwardAuth in front of Jellyfin client APIs. If buffering occurs, distinguish upload capacity, codec/burn-in cost and CPU/GPU utilization. Remote acceptance remains pending until measured on the real path.

## files FileBrowser native recovery and folder tests

1. During fresh storage deployment, set the recovery owner/password through hidden input. Keep it in your password manager. Open `https://files.DOMAIN` and verify native login before configuring publication.
2. Use **f > cleanup** to verify the native owner, remove the temporary rendered password and recreate storage. An interrupted cleanup retains protected recovery state; repeat it instead of deleting files yourself.
3. Use **o > files**, redeploy storage when approved, and test first OIDC login for a normal allowed account. Keep the native recovery owner independent of OIDC. A denied Authentik group must not obtain a native account/session.
4. Use **f > scopes** for the exact existing normal username. Choose `Personal` or `Shared`, an existing source-relative directory and whether creation/modification is needed. This replaces that user's other source grants with the displayed single scope. Use the UI for a deliberately reviewed multi-source policy.
5. Sign in as the normal user. List/download an allowed harmless file; try a known existing directory outside the scope. Expect denial or invisibility. If writes are enabled, upload and edit a disposable file inside the scope. Deletion remains disabled by the installer policy.
6. Repeat after logout and through native OIDC. Administrator tests do not establish normal-user isolation. On failure, compare source name, scope and native global administrator flag; OS file ownership is a separate check.

Expected: fresh native recovery/OIDC login, intended source only and actual access tests. See [storage](storage.md) for bootstrap recovery and preserved quota/global settings.

## kuma Database, owner and health monitors

1. Open `https://status.DOMAIN`, complete ForwardAuth and choose SQLite on a genuinely fresh Kuma database-selection screen. Do not force a different database backend on an initialized instance.
2. Use **k > bootstrap** with a strong native owner password. Repeating the same setup verifies the owner; a different existing owner/password is not reset. Enroll native MFA in Kuma afterward if desired and retain recovery material.
3. Use **k > health** for the listed internal HTTP readiness checks, local DNS and Authentik HTTPS/certificate check. Select only installed/configured services. TLS verification stays enabled, redirects are rejected, and only HTTP 200 is accepted.
4. Use **k > monitors** separately if TCP checks are useful for additional services. A TCP success does not establish application readiness. A DNS success proves a response, not necessarily the intended address; compare `auth.DOMAIN` with `LAN_IP` separately.
5. Wait for at least two monitor intervals and inspect the result/history. Check certificate information and configure Kuma's certificate warning-day settings to your desired thresholds. Attach notifications using the Resend procedure.
6. For a controlled failure/recovery test, create an explicitly disposable monitor pointing to an unused local test port and attach only the test notification; verify failure delivery, then test recovery with an isolated test endpoint. Do not stop production DNS or unplug media as a monitor test.

On failure, check internal hostname/network reachability, the exact health path, TLS hostname/chain and native service readiness. Do not enable ignored TLS or accepted redirects to turn a failed readiness check green. Successful monitor configuration/readback is not a successful heartbeat.

## icloud Custom-domain sender, recipient and actual delivery

1. Verify the custom-domain sender in iCloud Mail and generate an Apple app-specific password; follow [mail setup](email.md).
2. Use **e** for Authentik SMTP settings, recreate identity explicitly and send its documented test message.
3. Use **k > icloud** with the Kuma owner, exact monitor IDs, sender, recipient, full iCloud login and app-specific password through hidden input.
4. Approve the test email, check inbox delivery, then observe controlled monitor failure and recovery. Verify only the intended monitors have this notification.
5. If migrating from Resend, remove the old notification assignments only after successful iCloud delivery. Preserve iCloud DNS records during reinstall cleanup.

Expected: correct custom-domain From address, working identity email flow and selected monitor alerts. SMTP acceptance alone does not prove inbox delivery. Existing per-stage SMTP settings may override Authentik global settings.

## resend Verified sender, recipient and actual delivery

1. In your own Resend account, add the sender domain under **Domains**. Copy its required verification records into the authoritative DNS zone exactly as shown. Do not overwrite conflicting SPF/DKIM/DMARC records blindly; reconcile existing mail configuration first.
2. Wait until Resend reports the domain verified. Select an allowed sender address on that domain and an explicit recipient mailbox you can inspect. Sender verification is distinct from application login.
3. Create a sending API key with the narrowest supported scope. Copy it directly into **k > resend** through hidden input; never place it in host.env, screenshots or shell arguments.
4. Choose exact existing monitor IDs. Review sender, recipient and selected IDs, then approve the test send and assignment. Other monitors and notification assignments remain intact; this is not apply-to-all.
5. Inspect inbox and spam/quarantine. Confirm the test's recipient and timestamp. Provider acceptance alone is not proof of inbox delivery.
6. Verify the notification is enabled on each selected monitor and absent from unintended ones. Perform a controlled disposable-monitor failure and recovery test.

If delivery fails, inspect verified-domain status, sender spelling, key permissions, recipient/provider restrictions and mailbox filtering. Retry deliberately: each approved retry sends another test. Do not expose the API key in troubleshooting output.

## beszel Native hub and host agent

1. Open private `https://monitor.DOMAIN`, complete administrator ForwardAuth and create/sign in to the native Beszel owner. Save its native password; the proxy login does not replace it.
2. Choose **Add System**, name the host and select the Unix-socket connection workflow supported by the pinned hub. Obtain the displayed hub public key and agent token privately. The hub alone has no host metrics.
3. Download the official agent archive and matching checksum for the hub version and actual host architecture. Use installer **b**, which verifies archive/hash/ELF/version and asks before installation/start. Do not execute a downloaded install script blindly.
4. Configure the hub socket path `/beszel_socket/agent/beszel.sock`. The managed host agent uses its dedicated account, systemd credentials and no Docker socket. Do not add it to the docker group to fix a connection issue.
5. Verify CPU, memory, network and intended mount metrics change over time. Check `systemctl status homelab-beszel-agent.service` and its journal if disconnected; compare socket path, version and hub key/token without dumping credentials.
6. Reboot only in an approved maintenance window and verify metrics resume. After a hub upgrade, install the version-matched agent and explicitly restart it. Keep the prior version for reviewed rollback.

Expected: actual host metrics and reboot persistence, with no Docker authority. See [agent installation](monitoring.md) for exact file/unit locations.

## dashboard Private dashboard

1. Open the configured Homepage hostname from an allowed LAN/Tailscale source and complete Authentik authentication.
2. Follow each selected application's link. Check its hostname, TLS certificate and intended authentication flow; a dashboard link does not grant native application access.
3. In a separate private session, verify an account outside the intended group is denied. Repeat from an unapproved external source.
4. If a link fails, check the application's selection, DNS, route and readiness. If access is too broad, review its group/source policy before enabling remote publication.

Expected: only intended users can open the dashboard and each linked service retains its own access controls. Dockge remains optional; this walkthrough does not enable its `admin` profile.

## dockge Private administration

1. Enable the persistent `admin` profile only for trusted administrators; this grants a service Docker authority. Keep console/SSH recovery independent of Dockge.
2. Open `https://docker.DOMAIN` from an allowed LAN/Tailscale source and complete every configured authentication layer. On first use, create the native Dockge owner and save the password privately.
3. Verify existing stacks appear from the recorded source checkout. Source is read-only; use repository development/releases for Compose changes, not Dockge's editor.
4. From an unapproved external source, verify the route is denied and is absent from the Cloudflare allowlist/public Jellyfin listener. Changing only the Host header on the public listener must not expose it.
5. After a source release change, verify the container was recreated and sees the intended release directory. Do not use a base-only Dockge recreate for stacks requiring managed proxy/acceleration overrides.

If access fails, distinguish private-source denial, ForwardAuth and native login. Inspect source mounts and configured profiles without opening the Docker API or adding a public route. See [management](management.md).

## n8n Community owner and workflow

1. Open local `https://n8n.DOMAIN`, complete ForwardAuth and finish the native first-owner screen with your own email/name/password. If already initialized, sign in; do not reset the database.
2. Keep Community edition. Native OIDC is not supplied by this integration. Sign out and test both authentication layers again; verify a denied proxy user cannot reach the editor.
3. Import one repository example as inactive. Configure its internal service URL and native credential in n8n's credential editor, never in the exported JSON committed to Git.
4. Execute with disposable input using a manual trigger. Inspect the output and errors privately; execution history can contain sensitive payloads.
5. For a webhook, configure explicit header/signature authentication. Test incorrect/missing credentials fail, then test the correct credential. Publish only the production `/webhook/` path after reviewing the workflow's effects.
6. Activate schedules only after target/rate/side effects are understood. On restored-credential failures, verify the original database and `N8N_ENCRYPTION_KEY` were restored together; a new key cannot decrypt old credentials.

Expected: native owner login and one deliberate successful workflow, with unauthorized webhook calls rejected. See [automation](automation.md).

## ai Optional resources, owner and native OIDC

1. Explicitly select AI only after resource discovery. Use **i > budget**, review available RAM/CPU under normal media load, then apply the reviewed deployment. Limits are not reserved memory or proof of performance.
2. Use **i > bootstrap** only for zero native users. Verify native owner login, then **i > cleanup**. Existing owners are not reset. Keep the password independently of Authentik.
3. Use **o > ai** for the restricted provider. In WebUI admin settings, set the new-user role to pending. Obtain a temporary native administrator credential using the credentials procedure and run **i > oidc**.
4. Test a fresh allowed OIDC user, a denied user and the independent native recovery owner. Approve only the intended pending account; do not enable automatic email merging or administrator role mapping as a shortcut.
5. Review the model's license, explicit tag, download size and memory needs. Use **i > model**; approve download separately. Refusing download still permits a test of an installed model.
6. Test a harmless prompt, then monitor memory/swap and simultaneous media playback. If pressure occurs, stop loading the model and reduce its size/context before increasing limits. Successful inference is not proof of language quality or sustainable capacity.

Expected: removed bootstrap secrets, persistent OIDC, restricted users and an explicitly approved model test. See [AI operations](ai.md).

## remote Tailscale, Tunnel and optional public streaming

1. Complete local native owners/permissions first. Enroll the server and administrator devices personally in Tailscale; complete any MFA/device approval.
2. Use **t** from a retained LAN recovery session. Review only `LAN_IP/32`, source NAT off, DNS acceptance off on the server, and explicit administrator-device Tailscale `/32`s in `ADMIN_CIDRS`.
3. In the Tailscale admin console, open the server machine's route settings and approve only that `/32`. Review grants/ACLs so intended administrators can reach the required server ports; do not approve a whole-LAN route or broad all-to-all access.
4. In Tailscale DNS settings, add `LAN_IP` as a restricted nameserver for `DOMAIN` (split DNS). Do not make it the global resolver unless separately intended. On a mobile hotspot, test DNS, private HTTPS and SSH with Tailscale enabled; verify another unapproved account/device is denied.
5. For ordinary tunnel web apps, use steps 9–10 with locally managed credentials and an explicit hostname list. Keep private administration and Jellyfin streaming excluded. Resolve DNS conflicts individually without overwriting existing records.
6. For public Jellyfin, compare the router WAN address with your public IPv4 and ISP documentation; private/CGNAT WAN addressing needs ISP action or a different access design. Measure upload capacity before selecting stream limits.
7. Follow [public HTTPS/DDNS setup](remote-access.md): enable the separate Jellyfin listener, forward router WAN TCP 443 to `LAN_IP` TCP 9443, use the exact DNS-only A record and reviewed DDNS binding. Do not forward 443 to the shared private listener.
8. With Wi-Fi and VPN off, test fresh Jellyfin login/playback and denial of other hostnames on that public listener. Then repeat local/Tailscale access. No tunnel or DDNS success substitutes for this external test.

If split DNS fails, check device DNS acceptance, approved route, grants for UDP/TCP 53, firewall and AdGuard listening. If the public route fails, check CGNAT, WAN forward, ISP filtering, DNS-only status and listener readiness. Do not expose admin ports to diagnose it.

## recovery Backup, staged restore and reboot

1. Use step 11 to initialize backup, run a backup and integrity check. Retain the Restic password offline before relying on the repository. Check the selected backup target is the intended device/backend.
2. Restore into a new staging directory using [disaster recovery](disaster-recovery.md). Never choose the live appdata directory. Keep the matching source release and encryption keys with the protected recovery set.
3. Use **v** for staged SQLite integrity and explicitly approved isolated logical PostgreSQL imports. A successful SQL import does not prove native login or decryption; test those in an isolated recovery environment before production replacement.
4. Only then enable reviewed backup/check timers. Inspect their next-run times and verify a completed scheduled run later.
5. Install guarded units. Enable only selected stacks/profiles, including explicitly selected AI. Test firewall persistence with a second SSH session and console recovery available.
6. Reboot in a maintenance window. Check failed units, actual UUID mounts, intended services, local DNS/TLS, fresh native/OIDC login, FileBrowser access, playback, host metrics and one external-network path. Inspect journals before resetting failed units.
7. For release updates, use step 12: verified release, prepared-state backup, external configuration retained. Source rollback is not database rollback; restore compatible state into staging first. Repeat reboot acceptance after the eventual approved deployment.

If mount identity or decryption fails, stop dependent applications and retain the staged data/keys. Do not repair disks, overwrite production, or regenerate encryption keys to make a recovery test pass.

## acceptance Recording evidence and resuming

1. Use **a** to select/adopt an existing managed stack without redeployment. Inspect container state separately from native configuration.
2. Record configured only after reviewing native settings and recovery. Run a supported native API check; it proves API availability, not browser login, integration correctness or actual file access.
3. Perform the relevant positive and negative browser/device tests above. Record manual confirmation only after all listed application checks pass.
4. On interruption, reconnect with the same host.env. **w** resumes its saved task; an unfinished adapter stays pending. A task marked as executed is not automatically application acceptance. **previous** revisits earlier tasks; **back** exits without losing progress.
5. Reconfiguration/redeployment invalidates affected acceptance. Review any existing publication separately; revocation alone is not route withdrawal. Use **d** to close tunnel routes when access must stop.

Expected: selected, configured, started, native verified and manually confirmed remain distinct. A historical guide checkbox or healthy container never authorizes unfinished public onboarding.

## family Pinn owner and household acceptance

1. Complete the installer identity and local DNS step. On your home network open `https://family.DOMAIN`, substituting your service domain. Sign in to Authentik with the named administrator in `homelab-admins`.
2. Select **Log in as main admin** in Pinn. The initial password on a new instance is `Admin`. Immediately choose a unique password and store it in your password manager. Create a family and a profile for each person.
3. Now grant the intended users the `family-users` group in installer menu **u**. In a fresh browser check one allowed and one denied account. Have a member add a shopping item and verify it appears on a second device. Authentik controls access to the site. Pinn manages each household's profiles and permissions.
4. For VPN-free access, create an ordinary Pinn member profile for each person (including a separate profile for an administrator's everyday use). Confirm Pinn under installer menu **a**. Complete tunnel credentials in step 9. In step 10 select `auth,family`, adding any other hostnames you want to keep. Test `https://family.DOMAIN` on mobile data with Wi-Fi and VPN off: sign in through Authentik, select the family and member, then open the calendar and update a shared list. Verify that an unauthorized Authentik user, Pinn admin login and the PocketBase dashboard are denied. The member address exposes shared areas, calendars and basic tasks. For administration and the full feature set use `https://family.DOMAIN` on the LAN or through Tailscale.
5. Enable `homelab-family.service` after local acceptance. Select the `family-health` monitor in Uptime Kuma. After a restart verify that the list remains. Run a Restic backup, restore to a new staging directory, run SQLite integrity verification and check the items in a separate test instance.

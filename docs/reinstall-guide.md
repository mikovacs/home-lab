# Reinstalling the complete HomeLab

Use the release's `install.sh`. After starting selected applications, **w** runs the ordered onboarding walkthrough. The [manual procedures](manual-steps.md) give numbered instructions, expected results and troubleshooting for every personal/device/provider task. The installer menu's **g** opens this guide one section at a time and records explicit acceptance outside the checkout. It does not replay provider mutations or restart applications. Enter `back` to return. Never copy secrets from an old installation into Git. For a replacement server, decide first whether to restore existing application databases or create new accounts; do not bootstrap over restored state.

Before retiring an existing host, follow [cleanup and reinstall boundaries](reinstall-cleanup.md). Decide user access using the [group catalog](users.md), and prepare [iCloud SMTP](email.md).

Follow this execution order for a new host or a staged replacement. On a restored host, inspect/adopt matching state instead of repeating bootstrap. Menu confirmations are acceptance records, not substitutes for the result in the final column.

| Order | Execute | Accept only after |
| --- | --- | --- |
| 1. Debian, hardware, disks | Steps 1–4; `p` discovery; confirm existing UUID mounts and numeric service IDs | Correct devices/mounts, readable paths, retained media/hardlinks; no format or recursive permission change |
| 2. Proxy, DNS, TLS | Steps 5–7 provision Traefik/AdGuard/Authentik; set router DHCP DNS manually | Valid local HTTPS and service-to-service DNS; no public fallback DNS masking split DNS |
| 3. Identity and authorization | Step 7 groups/policies; `u` named users; `o` native providers; enroll MFA/recovery manually | Allowed and denied fresh accounts tested; native login distinguished from ForwardAuth |
| 4. qBittorrent | Change initial password manually; `m > paths / preferences` | Native login, categories, shared `/data`, reviewed seeding policy; existing torrent paths retained |
| 5. Arr and indexers | `m > connections`; personal nCore setup; `m > sync / verify-sync` | Native connection tests and actual indexers in both destinations; no global forced sync |
| 6. Existing libraries | `l` for a reviewed folder/title ID or native unmonitored import | Correct title/path, no search/download, retained files and hardlinks |
| 7. Bazarr | `c > bazarr`; choose providers/accounts and assign language profile manually | Both native connections, Hungarian preference and English fallback; review before subtitle searches |
| 8. FileBrowser | Step 8 first owner; `f > cleanup`; `o > files`; `f > scopes` | Fresh OIDC/recovery login plus actual allowed/denied read and selected write tests |
| 9. Jellyfin accounts/libraries | `j > bootstrap / libraries / new-viewer / network` | Owner/viewer access, correct library visibility and TV/tablet playback |
| 10. Jellyfin stream/acceleration | `c > jellyfin`; `c > acceleration` only with verified device | Configured per-stream cap, retained user overrides, actual remux/transcode speed and hardware use |
| 11. AI opt-in | Step 8 explicit AI selection; `i > budget / bootstrap / cleanup / oidc / model` | Temporary secret removed, recovery/OIDC login, explicitly approved model inference within budget |
| 12. n8n Community | Native owner setup behind ForwardAuth; create a disposable workflow | Native account works; no claim of Community native SSO; credentials remain private |
| 13. Private administration | Explicit `admin` profile for Dockge; set native owner | LAN/Tailscale access works; public and tunnel denial tested |
| 14. Kuma/notifications | `k > bootstrap / monitors / icloud`; verified iCloud custom-domain sender | Selected monitors receive test/failure/recovery notifications; inbox delivery observed |
| 15. Beszel host | Native hub owner/system; `b` reviewed agent package/credentials/unit | Host metrics, pinned agent, no Docker socket, restart after reboot |
| 16. Cloudflare Tunnel | Steps 9–10 locally managed credentials and exact allowlist | TLS origin checks, exact nonconflicting DNS and external allowed/denied logins |
| 17. Tailscale | Personal enrollment, then `t`; manual route approval/grants/split DNS | Only server LAN `/32`, source NAT off, explicit admin device `/32`s; hotspot DNS/SSH/HTTPS tests |
| 18. Public Jellyfin opt-in | [Public listener and DDNS](remote-access.md); manual CGNAT/upload/router checks | DNS-only A, WAN 443 → LAN 9443, working DDNS, external playback; every admin hostname denied |
| 19. Backup and restore | Step 11 backup/check/stage; `v` SQLite and isolated logical DB import | Database checks, required encryption keys, offline Restic password; only then timers |
| 20. Guarded boot | Step 11 reviewed systemd/firewall; preserve selected profiles/AI | UUID mount dependencies, DNS/OIDC readiness, second-session SSH access and expected services after reboot |
| 21. Release and recovery | Step 12 verified release plus prepared-state backup; [release recovery](releases.md) | External config retained, staged rollback available and complete host reboot acceptance repeated |

If an API write succeeds but its response is lost, reconnect and repeat the **same** reviewed action. Adapters read the native state again, reuse matching objects and stop on conflicts. Personal authorization, physical device tests and external network acceptance must be repeated where applicable; they are never inferred from a healthy container. Do not enable publication or timers to bypass unfinished acceptance.

## 01 Foundation

1. Follow [OS installation](os-installation.md) and [installation](installation.md), steps 1–6. Record the LAN address, interface, existing disk UUIDs and media UID/GID. Keep the server address reserved in DHCP.
2. Retain existing media; inspect mount identity before any deployment. Do not format or recursively change ownership.
3. Run step 7 to provision identity and DNS. Enroll MFA and save recovery codes offline. Test an allowed and a denied user.
4. In the router's **LAN / DHCP DNS** settings, advertise only the AdGuard server address. WAN upstream DNS is a different setting. Renew Wi-Fi/DHCP leases on clients and verify their assigned DNS.
5. Check exact service rewrites in AdGuard. A public fallback DNS does not guarantee filtering or split DNS: clients can use it at any time. With only AdGuard, DNS availability depends on this server.

## 02 Application selection

1. Run step 8: choose media, storage, monitoring, management and automation; explicitly opt in to AI only if resources permit.
2. Select persistent profiles `bazarr,admin` for Bazarr and Dockge. Review resource limits before starting AI.
3. A running container is not completed onboarding. Finish the sections below and record each application separately in menu **a**. Use [application checks](installation-checks.md).
4. Keep remote publication disabled until native owners and permissions work locally.

## 03 Media automation without redownloads

1. In qBittorrent Web UI settings, replace the temporary administrator password. Save and test a fresh login.
2. Review **m > preferences** for connection/seeding settings, preserving existing torrent paths. Use installer **m > paths** to review/create missing categories and library roots through native APIs, or follow the manual steps below. Use the shared `/data` layout from [media setup](media.md). Create `movies` and `tv` categories with separate download directories below `/data`; library roots are `/data/media/movies` and `/data/media/tv`.
3. Configure connection/upload and seeding limits deliberately for your tracker. Do not enable automatic removal of downloaded data. Test connectivity.
4. Use **m > connections** to test/reconcile Radarr/Sonarr download clients and Prowlarr application connections, then **m > sync / verify-sync** after personal indexer setup. Manual fallback: in Radarr and Sonarr, add qBittorrent under **Settings > Download Clients**, using its internal Docker hostname, configured Web UI port and native credentials; select the matching category. Test, then save. Do not use the Authentik-protected public URL for service APIs.
5. In Prowlarr **Settings > Apps**, add Radarr and Sonarr using internal service URLs and their native API keys. Test and save each. Keep API keys outside source and logs.
6. Add nCore under **Indexers**, entering your own credentials directly in the UI. Test, save and synchronize applications. Verify the indexer appears in both Radarr and Sonarr.
7. Use **l** to register one explicitly mapped existing title, or import existing libraries using **Library Import**. Match titles and paths, choose **Unmonitored**, and leave automatic search disabled. Review the import list before confirming. Do not use Search All. Verify files are present and download queues remain empty.
8. Enable hardlinks where supported. Preserve the common `/data` mount; do not solve path problems by copying or moving the existing library.
9. Use **c > bazarr** to test and configure native Radarr/Sonarr connections and create the Hungarian/English profile while retaining existing profiles. Configure Hungarian subtitles and English fallback; select available providers and test them. Provider accounts are personal setup. Review missing subtitles before starting bulk searches.

## 04 Authentication and access

1. Follow [authentication](authentication.md) for each native OIDC integration. ForwardAuth alone does not sign in to an application's native account.
2. Radarr: use the separate confidential `radarr-oidc` provider, strict `/signin-oidc` callback and `/signout-callback-oidc` logout callback. Compare the actual failed request's client ID and redirect URI with that provider; do not edit the proxy provider by mistake.
3. Verify discovery from inside Radarr, correct authority, client credentials and exact allowed OIDC user. Test in a fresh private browser session. A working old cookie is not a new-login test. Never disable authentication to fix an OIDC mismatch.
4. FileBrowser: use **o > files** for native OIDC, **f > cleanup** after verifying the recovery owner, and **f > scopes** for an existing normal user as described in [storage](storage.md). Test a normal user's actual folder visibility and write permissions, plus the administrator's access. Do not grant broad filesystem access to solve a login issue.
5. Open WebUI: bootstrap the first owner using [AI onboarding](ai.md), remove the temporary bootstrap credentials after successful login, then configure native OIDC and retain recovery login.
6. n8n Community keeps its own native account behind Authentik. Save its password in a password manager. Jellyfin retains native accounts for TV/mobile compatibility.
7. Test allowed and denied users at each endpoint before publishing. Keep Dockge and other administration private.

## 05 Jellyfin and AI

1. Use **j > bootstrap** for the native owner, **j > libraries** for existing movie/TV paths, then **j > new-viewer** for restricted native viewers. Reuse the same owner/viewer password after interruption. Registration does not scan or modify media. Review scan/provider options separately.
2. Test local playback on a tablet and TV. Inspect playback information: Direct Play, remux or transcode. Remux changes the container without re-encoding video.
3. After **r** has recorded and pinned the actual Traefik address, use **j > network** to review/apply the actual LAN CIDR and that single trusted proxy; UPnP/discovery are disabled. Conflicting existing trust ranges require review. Restart if requested.
4. Use **c > jellyfin**, or **Playback > Streaming**, to set the desired internet bitrate limit (this installation uses 10 Mbps per stream). Leave individual user overrides empty to inherit it. This is not a total upload cap. Test a high-bitrate movie remotely and inspect transcoding speed; do not assume CPU-only transcoding is fast enough.
5. Hardware acceleration requires device/codec/permission checks and persistent deployment configuration; follow [media acceleration](media.md), not only the UI switch.
6. On a constrained 8 GiB AI host, begin with `AI_MEMORY=2g`, `AI_CPUS=1`, `WEBUI_MEMORY=1g`. Use **i > budget / model** to save the budget and explicitly approve a reviewed small model download/inference test; verify its current license and memory needs. Small models can produce poor Hungarian; successful inference does not imply good answer quality.
7. Verify WebUI login and model selection. Model loading happens on demand while the Ollama service remains running. Monitor memory under normal media load.

## 06 Monitoring and automation

1. Use **k > bootstrap** for the Kuma owner after native database selection. Create Beszel and n8n native owners through their protected local routes. Configure Dockge using [management](management.md).
2. Use **k > monitors** to reconcile selected TCP checks. Add availability checks for the selected applications in Kuma. Test actual internal health endpoints; an Authentik redirect alone is not application health.
3. Use **k > icloud** for your verified iCloud custom-domain sender and chosen recipient; follow [mail setup](email.md). Enter the app-specific password only through hidden input. Send a test, verify delivery, save, then verify the notification is enabled on every intended monitor (including existing ones).
4. Add the server in Beszel and use **b** to install the version-matched host agent following [monitoring](monitoring.md). Keep Docker monitoring disabled unless root-equivalent Docker access is explicitly reviewed. Verify metrics after a reboot.
5. Create n8n workflows deliberately and test with disposable inputs before activating schedules. Do not import credentials or enable arbitrary downloaded workflows automatically.

## 07 Remote and private access

1. Run steps 9 and 10 for a locally managed Cloudflare tunnel. Publish only the reviewed application allowlist. Resolve conflicting DNS records individually; never overwrite them blindly.
2. If removing Cloudflare Access's separate email-code gate, first verify Authentik/native authentication on every published route and test a denied user. Do not remove the tunnel or DNS records as a substitute.
3. Follow [Tailscale setup](remote-access.md): enroll server and admin devices, advertise only the server LAN `/32`, approve it, disable subnet source NAT, and restrict grants to required admin devices/ports.
4. Add each approved admin device's Tailscale `/32` to `ADMIN_CIDRS`, retaining LAN recovery access. Configure restricted DNS for the domain to AdGuard. Test UDP/TCP DNS, SSH and private HTTPS from a hotspot before persisting firewall rules.
5. For public Jellyfin, follow the complete opt-in [HTTPS and DDNS procedure](remote-access.md). Check public IPv4/CGNAT and upload capacity first. Forward only WAN TCP 443 to the separate LAN TCP 9443 listener, never the shared admin listener.
6. Use an exact DNS-only A record, bind the DDNS helper to that reviewed record, run its preflight/update, and enable its timer. Verify repeated successful service runs and the next scheduled run. A no-change update does not test an ISP address change.
7. Test login and playback over mobile data with Wi-Fi and VPN off, then local playback again. Test that non-Jellyfin hostnames cannot reach administration through the public listener.

## 08 Recovery and boot acceptance

1. Complete step 11: create a backup, check it and restore to a new staging directory following [disaster recovery](disaster-recovery.md).
2. Run the staged database verification commands in [disaster recovery](disaster-recovery.md). Import the staged Authentik/n8n logical dumps into isolated temporary databases and test password authentication. Check restored SQLite integrity and required encryption keys. Never restore over live data for this drill.
3. Save the Restic password offline/in a password manager, then enable backup/check timers. Check their next-run times.
4. Enable guarded boot units for media, storage, management and explicitly selected AI. Enable mount-guard/monitor timers. Test firewall access with a second SSH connection before persistence.
5. Reboot with console recovery available. Check failed units, mounts, all intended containers, DNS, Authentik, Jellyfin, FileBrowser, Dockge, AI and Tailscale from another network.
6. Inspect monitor alerts: a disk-usage warning can intentionally produce a failed monitor unit; do not hide it with reset-failed or call it a boot failure without reading its journal.
7. Run step 12 to review the installed release. Keep source immutable and save host-specific state outside it. A reinstall needs the release plus protected configuration/backup and recovery keys, never credentials committed to Git.

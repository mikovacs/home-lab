# Retiring configuration before a reinstall

This is a manual, per-resource procedure, not a wipe script. Reinstalling Debian does not remove Cloudflare or Tailscale configuration. Decide whether this is a migration preserving application state or a fresh application installation preserving only files/media. Record that choice per application before taking anything offline.

## Preserve a recovery path first

1. Verify local console or LAN SSH access independent of Tailscale, Cloudflare and DNS. Keep a second session open. Record server address, router settings, disk UUIDs, numeric file owners and the installed release.
2. Create and verify a complete backup and a staged restore using [recovery](disaster-recovery.md). Retain the Restic password offline. Preserve protected host configuration, application encryption keys, database dumps and native recovery credentials together. A backup on the same machine alone is not protection against losing that machine.
3. Inventory exact provider resources: account/zone, tunnel UUID, hostname/type/target of DNS records, Access applications/policies, scoped API tokens, Tailscale machine IDs/routes/grants/DNS and router forwards. Keep exports privately. Never put tokens, mail passwords or database contents in Git.
4. Decide which resources the replacement will reuse. Reusing Authentik and native databases preserves identity relationships; fresh Authentik subjects may require deliberate relinking in Files, Yuvomi and other native apps. Do not import old secrets selectively into a fresh unrelated database.
5. During the outage, deliberately replace router DHCP DNS with a working temporary resolver if this server is the only DNS server. Renew client leases as needed. Restore the intended split DNS after the new AdGuard is verified; do not leave a public fallback masking failures.

## Cloudflare

1. Withdraw local tunnel routes with installer **d** and verify external denial. This does not withdraw the separate public Jellyfin listener. Remove that router forward and disable its DDNS timer separately if enabled. For a permanently retired tunnel, stop its connector and prevent its old stack from starting again.
2. In the Cloudflare account, identify the exact old tunnel UUID and all connectors. Decide reuse or removal. For removal, stop every old connector before deleting that tunnel. The replacement uses locally managed tunnel credentials; a remote connector token is not a substitute. See [Cloudflare tunnel management](https://developers.cloudflare.com/tunnel/platform/changelog/).
3. In the zone's DNS records, inspect each old HomeLab hostname. Remove only records confirmed obsolete and pointing to the retired tunnel UUID or old public Jellyfin address. Check for stale wildcards and AAAA records too. Do not delete the zone, change nameservers, remove unrelated sites or overwrite a conflicting record. Tunnel routing and DNS are separate resources; see [Cloudflare routing](https://developers.cloudflare.com/tunnel/concepts/routing/).
4. In Zero Trust Access, inspect old HomeLab applications, policies and service tokens. Remove an obsolete application only after its public route is withdrawn or the replacement's authentication has passed allowed/denied tests. Removing Access alone can expose an otherwise unprotected origin. Do not remove a shared policy or identity provider used by other applications.
5. Review account API tokens used for tunnel provisioning, certificate DNS challenges or Jellyfin DDNS. Revoke only retired tokens after checking other consumers. Keep the replacement's required DNS challenge access. Review private network routes separately if an old tunnel advertised them.
6. Preserve all iCloud custom-domain MX, SPF, DKIM, verification and DMARC records. They are not HomeLab application DNS. Recheck mail delivery after DNS cleanup. Flush only relevant client caches if stale application results persist.

## Tailscale

1. Work from console/LAN, not the connection being removed. Record the old server's machine identity and Tailscale addresses. Disable its approved advertised route in the admin console before retiring the router; ensure another router is not relying on the same policy.
2. Review tailnet DNS and remove or replace only the restricted nameserver pointing to the retired AdGuard/server. Retain unrelated restricted domains and resolvers. Review grants/ACLs, host aliases, tag ownership, auto-approvers and SSH rules referring to that server; remove only obsolete entries. Use the policy editor's validation before saving. [Tailscale DNS](https://tailscale.com/docs/reference/dns-in-tailscale?q=split+dns) describes the shared DNS settings.
3. Log out the old server with `sudo tailscale logout` when ready to disconnect it. Remove that exact device from the admin console's Machines page and revoke unused enrollment/auth keys or dedicated OAuth credentials. Uninstalling the client alone does not remove the device from the tailnet; see [device removal](https://tailscale.com/docs/features/access-control/device-management/how-to/remove).
4. If retaining Debian, stop/disable `tailscaled` and use the distribution's package manager to uninstall only if it is no longer needed. Handle any retained Tailscale state using the [official uninstall procedure](https://tailscale.com/docs/features/client/uninstall). Do not reuse an old node state on two machines. A replacement enrollment can receive a different Tailscale address; update the explicit `ADMIN_CIDRS` entries accordingly.
5. Review HomeLab's host forwarding, firewall and systemd configuration against the old environment. Do not flush the whole firewall or delete shared network configuration. Keep LAN recovery access and apply a reviewed replacement configuration. Re-enroll the replacement, approve its server-only `/32`, review source NAT/grants/DNS and test from a hotspot before removing the last recovery route.

## Host and application state

| State | Reuse or retire deliberately |
| --- | --- |
| Existing media/downloads and personal/shared files | Preserve in place, including hardlinks and numeric ownership; never format, reorganize or recursively change permissions |
| Host environment and wizard progress | Privately archive the selected external configuration directory; a fresh install uses a new configuration/progress directory and repeats acceptance, not old completion flags |
| Application databases and secrets | Restore matching backups together, or start with new separately reviewed empty application directories; never bootstrap over restored data |
| Restic repository and recovery password | Retain until a new complete backup and staged restore have passed; do not delete as installation cleanup |
| Authentik/native users | Keep recovery owners; revoke retired sessions, API tokens, OIDC grants, device tokens and shared links in the application that issued them |
| iCloud/Resend credentials | Revoke obsolete app-specific passwords/API keys only after identifying every consumer and testing replacement mail |
| Router | Review DHCP reservation/DNS, forwards, UPnP mappings and old server addresses; preserve unrelated household settings |
| Host units/configuration | Inventory HomeLab systemd units/timers, Docker drop-in, firewall, sysctl, fstab, Samba and AdGuard rewrites; stop/disable exact retired units before removing only reviewed HomeLab-owned config |

On a retained OS, use `systemctl list-unit-files 'homelab-*'` and inspect individual units with `systemctl cat UNIT` before disabling them. Also inspect the HomeLab Docker network-readiness drop-in; removing it changes Docker boot behavior. After reviewed unit-file removal, run `systemctl daemon-reload`. Keep active mount dependencies and shared Docker/network configuration intact until all dependent services are stopped. Use the managed controller to stop the exact stacks. Do not use blanket Docker prune, `down -v`, recursive deletion or a global firewall reset as a cleanup shortcut.

An OS reinstall and any formatting remain manual. Identify and disconnect preserved external storage where practical before operating on the OS disk. Existing application-state deletion is also a separate manual decision after verified backup; this repository provides no bulk erasure procedure. You can get a clean installation by choosing new empty application state while keeping old state available for recovery.

## Decisions to settle before rebuilding

- Which people need which application, and who is the recovery owner? Use the [group catalog](users.md); keep the single-user Radarr OIDC limitation explicit.
- Which native identities/data survive? Decide whether Yuvomi households/calendars, Jellyfin users/history, n8n workflows/keys and download-client state are restored or rebuilt.
- What should Files administrators see and be able to modify? Separate user content from secrets/backups; preserve read-only media access and test normal-user denial.
- Which applications are LAN/Tailscale-only, and which exact hostnames are public? Confirm how remote family members authenticate and recover accounts.
- Which address sends mail, who receives alerts, and what detects this server or DNS going completely offline? A monitor on the failed host cannot report its own total outage.
- What is the tolerated outage/data-loss window? Keep an off-host backup, recovery keys and a tested restore procedure consistent with that choice.

Finish by testing external route denial on retired services, intended DNS resolution, iCloud delivery and LAN recovery access. Then follow the [reinstallation order](reinstall-guide.md), with fresh browser, native-device and reboot acceptance before publication.

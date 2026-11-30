# Pinn family organizer

1. Complete the installer identity and local DNS step. On your home network open `https://family.DOMAIN`, substituting your service domain. Sign in to Authentik with the named administrator in `homelab-admins`.
2. Select **Log in as main admin** in Pinn. The initial password on a new instance is `Admin`. Immediately choose a unique password and store it in your password manager. Create a family and a profile for each person.
3. Now grant the intended users the `family-users` group in installer menu **u**. In a fresh browser check one allowed and one denied account. Have a member add a shopping item and verify it appears on a second device. Authentik controls access to the site. Pinn manages each household's profiles and permissions.
4. For access away from home, connect the device to Tailscale and use the same address with split DNS and an approved route to the server. Restrict the device to DNS and HTTPS where appropriate. Test on mobile data.
5. Enable `homelab-family.service` after local acceptance. Select the `family-health` monitor in Uptime Kuma. After a restart verify that the list remains. Run a Restic backup, restore to a new staging directory, run SQLite integrity verification and check the items in a separate test instance.

## Storage and upgrades

The pinned PocketBase image stores its database, uploaded files and key material under `APPDATA_ROOT/pinn-data`. The protected configuration directory is `APPDATA_ROOT/pinn-config`. Both are included in the quiesced Restic backup. HomeLab manages startup, HTTPS, updates and backups. In-app updates, downloadable executable add-ons and the upstream maintenance sidecar are outside this installation.

When upgrading a Tribu installation, first use the old release to remove `family` from the tunnel allowlist, make and verify a backup, and bring down its family Compose project without deleting volumes. Archive the stopped Tribu data directory separately and keep its secrets and the matching release for recovery. Re-run preparation and identity reconciliation on the new release. Pinn starts an empty household. There is no automatic transfer of accounts, calendars or lists.

# Storage preservation

```mermaid
flowchart TB
  OS[Primary internal drive] --> Repo[/srv/homelab/repository]
  OS --> State[/srv/homelab/appdata]
  OS --> Secrets[/srv/homelab/secrets]
  OS --> Runtime[/srv/homelab/runtime]
  Data[Secondary UUID mount] --> Files[/mnt/homelab-data/files + shared]
  Data --> Models[/mnt/homelab-data/ai/models]
  Data --> Backup[/mnt/homelab-data/backups]
  USB[Existing external ext4 UUID mount] --> Downloads[/mnt/plex-media/downloads]
  USB --> Library[/mnt/plex-media/media/movies + tv]
```

## Identify and mount the disks

Record UUID, serial, model, size, filesystem and mount point before making changes. Preserve the external disk's existing ext4 settings; no reserved-block tuning is performed. Legacy /movies and /series are left untouched. Do not choose /dev/sda1 or infer identities from size alone. Keep downloads and library on the external filesystem to preserve existing hardlinks.

For fresh disks, mount-storage probes both existing ext4 UUID devices before any action and requires --confirm-storage to mount them. It refuses to hide nonempty directories or mount the OS filesystem. It never creates filesystems. Mounts must exist before configure-storage proposes fstab entries; bootstrap never mounts disks. configure-storage accepts only ext4 and requires --confirm-storage to edit /etc/fstab. It refuses conflicting entries and backs up the original. Manually review an existing non-ext4 secondary drive rather than coercing its fstab type. `nofail` permits emergency SSH boot without disks; services still fail their own UUID gates.

## Startup and missing disks

Media validation checks exact findmnt target, UUID, ext4, rw mode, a live matching block device, filesystem separation from /, required canonical directories, common device ID, POSIX traversal permissions, free capacity and visible entries. It does not create test files or links. Writeability warnings require manual ACL/ownership review. POSIX mode inspection cannot completely model ACLs or remote user mapping; validate a harmless approved upload separately. No recursive metadata changes are authorized by installation.

New fstab entries use `0 0`: no boot-time filesystem check/repair is scheduled. An existing nonzero pass number blocks configuration until manually reviewed; entries are never silently rewritten. [Debian systemd-fsck](https://manpages.debian.org/trixie/systemd/systemd-fsck.8.en.html) documents how nonzero pass numbers enable checks with automatic repair by default. Repair remains a separate manual decision.

The in-Compose guard independently checks expected UUID device number against the bind-mounted filesystem and validates canonical media directories, including their parents. Data consumers, including optional Dockge, have a similar guard. Every bind uses create_host_path:false. Media, files, Homepage, Dockge and AI do not use Docker auto-restart. Enable their repository-managed systemd mount bindings for guarded boot startup: media uses the media mount, while storage, management and AI use the data mount. See [daily operation](operations.md). The mount timer attempts every affected stack even if one stop fails, and reports failures. Missing media also stops storage conservatively because its optional media overlay may be active. Remount/redeploy is explicit. Never point DATA_ROOT or MEDIA_ROOT at a folder on the OS drive.

## FileBrowser access

By default FileBrowser Quantum sees personal and shared paths. Native administrators, including OIDC members of `homelab-admins`, can see all configured sources within the container service account's existing filesystem permissions. Normal users receive only their explicit scopes. Neither source is automatically granted to new users. Grant each normal user a reviewed scope; existing database grants are retained until explicitly reviewed. Use installer **f > media** to review and enable optional Media and Downloads sources. It persists `FILES_MEDIA_READONLY=yes`, renders both sources with default access disabled, and installs storage boot dependencies on both mounts. The controller includes `media-readonly.yaml` consistently, validates the media mount, and retains separate data/media UUID guards. Both added binds are read-only. Recreate storage explicitly after this step. To withdraw these sources, set `FILES_MEDIA_READONLY=no` in the selected host environment, render, reinstall managed units and recreate storage; review any retained native source grants before re-enabling. Do not mount appdata, secrets, Docker config, SSH keys or host /.

## Optional Samba

Samba is optional host integration. Install samba and samba-vfs-modules; create a dedicated local group/user and password using interactive smbpasswd; adapt config/samba/homelab.conf and run testparm. Bind only LAN interfaces, set `interfaces = lo <LAN-interface>` / `bind interfaces only = yes`, disable SMB1 and guest access, require signing where compatible. Add explicit LAN-only TCP 445 host firewall rules before the final drop; default firewall does not open Samba. Media share remains read-only. Add systemd RequiresMountsFor/BindsTo for both mounts before enabling smbd. Finder uses smb://<LAN-IP>/personal. No permission migration is automatic.

## Native FileBrowser onboarding

1. On the first storage deployment, enter a recovery administrator name and a password of at least 14 characters through hidden input. The installer writes `SECRETS_ROOT/files-bootstrap.json` mode 0600, then includes the credentials in the protected generated configuration. This prevents the native first-run password from being generated into container logs. An existing database is not reset; unknown nonempty application data blocks fresh bootstrap. Direct controller/boot startup also refuses a fresh database without matching protected rendered bootstrap credentials; use installer step 8 first.
2. Sign in through `https://files.DOMAIN` with that native owner and save the password in your password manager. Use **f > cleanup**: it verifies the administrator through the native API, stages cleanup in `files-bootstrap.verified`, renders without the initial password, recreates storage, then removes the staged secret. If interrupted, repeat cleanup; never delete the database to repeat first setup.
3. Provision OIDC with **o > files** and test a normal allowed user and a denied user in fresh sessions. Keep the native recovery account. First sign-in creates the OIDC account. `homelab-users` permits ordinary login; `homelab-admins` maps to the Files administrator role. Verify the actual native role after login, including existing accounts.
4. Use **f > scopes** with the exact existing username, `Personal` or `Shared`, and an existing source-relative directory such as `/alice`. The plan shows all current source grants and replaces them with **one** reviewed scope for that account. Read/download are enabled; create/modify require explicit approval; delete stays disabled. This replaces other source grants deliberately. For multiple-source policies, use the native UI and review every scope instead. Administrator accounts cannot be restricted with this tool.
5. Sign in as the target user, list/download a harmless existing file in the allowed directory, and try a known existing directory outside it. The latter must be denied or hidden. If write access was granted, upload and edit a disposable test file in the allowed folder; deletion should remain denied. Confirm both native and OIDC sessions. These tests remain manual evidence in **a**; successful API readback is not a browser access test.

Scopes are application permissions, not POSIX ownership. The installer refuses missing/symlinked/cross-filesystem target directories and does not create, move or chmod their contents. If a scope update is interrupted, repeat it: persisted matching grants are reused. If another administrator changed the grants after review, build a new plan. Password/MFA/global roles are not patched. Native API calls send the recovery password, optional TOTP and session token over stdin inside the container, never as command arguments. Native passkey-only MFA or a required password change must be completed in the browser first.

The adapter follows the pinned [FileBrowser user API implementation](https://github.com/gtsteffaniak/filebrowser/blob/v2.1.0-stable/backend/internal/web/users.go), including `which: ["scopes"]` and source-level permissions; do not copy older global file-permission examples.

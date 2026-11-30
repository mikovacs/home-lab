# Storage preservation

Select the layout in installer step 1. The choice describes filesystems and works with HDDs or SSDs.

| Layout | Files, models and default backup location | Media library and downloads |
| --- | --- | --- |
| `single` (fresh wizard default) | Debian ext4 filesystem, default `/srv/homelab/data` | Debian ext4 filesystem, default `/srv/homelab/media` |
| `external-media` | Debian ext4 filesystem | One separately mounted ext4 filesystem, internal or external |
| `separate` | Separately mounted ext4 filesystem | Another separately mounted ext4 filesystem |

## Identify and mount the disks

For a system-disk role, choose a dedicated directory beneath /srv on the writable Debian root filesystem. The installer discovers its UUID, verifies the block device, and creates missing directories after confirmation. Debian already mounts this filesystem. For separate roles, select devices from the numbered list or enter their UUIDs. Verify their model, size, serial and role. The installer mounts and persists only these separately assigned filesystems. Existing mounts at other paths and conflicting fstab entries require review. No formatting or repair is performed.

Keep a backup on another physical device or remote backend: a local Restic repository on a single disk cannot protect against loss of that disk. Settings without STORAGE_LAYOUT retain the separate-filesystem behavior. Prepared installations require an explicit migration to change layout.

### Select directories for a new or existing library

Choose **existing** to use the movie and TV directories already on the verified disk. Enter each path relative to its mount point: for example, `Movies`, `Series/TV Shows`, `Torrents/Finished` and `Torrents/Incoming`. The last two settings are the completed and incomplete download directories. The completed directory has `movies` and `tv` category subdirectories. Choose **new** to prepare missing library directories on an already formatted ext4 filesystem. Review the list before allowing directory creation. Existing directories keep their ownership and permissions.

The common container mount remains `/data`. With the example above, Radarr and Jellyfin use `/data/Movies`. Sonarr and Jellyfin use `/data/Series/TV Shows`. Restored applications with conflicting native settings need manual reconciliation. When the read-only FileBrowser media view is enabled, a custom layout exposes four scoped sources. Older configurations retain their default layout and source names.

## Startup and missing disks

Media validation checks exact findmnt target, UUID, ext4, rw mode, a live matching block device, the backing filesystem selected for the role, required canonical directories, common device ID, POSIX traversal permissions, free capacity and visible entries. It does not create test files or links. Writeability warnings require manual ACL/ownership review. POSIX mode inspection cannot completely model ACLs or remote user mapping; validate a harmless approved upload separately. No recursive metadata changes are authorized by installation.

New fstab entries use `0 0`: no boot-time filesystem check/repair is scheduled. An existing nonzero pass number blocks configuration until manually reviewed; entries are never silently rewritten. [Debian systemd-fsck](https://manpages.debian.org/trixie/systemd/systemd-fsck.8.en.html) documents how nonzero pass numbers enable checks with automatic repair by default. Repair remains a separate manual decision.

The in-Compose guard independently checks expected UUID device number against the bind-mounted filesystem and validates canonical media directories, including their parents. Data consumers, including optional Dockge, have a similar guard. Every bind uses create_host_path:false. Media, files, Homepage, Dockge and AI do not use Docker auto-restart. Enable their repository-managed systemd mount bindings for guarded boot startup: media uses the media mount, while storage, management and AI use the data mount. See [daily operation](operations.md). The mount timer attempts every affected stack even if one stop fails, and reports failures. Missing media also stops storage conservatively because its optional media overlay may be active. Remount/redeploy is explicit. System-backed roles depend on the Debian root mount; separate roles depend on the selected mount unit.

## FileBrowser access

On fresh wizard installations FileBrowser Quantum exposes the installed Compose stack directory and the personal and shared directories as read-only sources. Existing installations retain their configured folder access. Native administrators, including OIDC members of `homelab-admins`, can see all configured sources within the container service account's existing filesystem permissions. Normal users receive only their explicit scopes. Neither source is automatically granted to new users. Grant each normal user a reviewed scope; existing database grants are retained until explicitly reviewed. Use installer **f > media** to review and enable optional Media and Downloads sources. It persists `FILES_MEDIA_READONLY=yes`, renders both sources with default access disabled, and installs storage boot dependencies on both mounts. The controller includes `media-readonly.yaml` consistently, validates the media mount, and retains separate data/media UUID guards. Both added binds are read-only. Recreate storage explicitly after this step. To withdraw these sources, set `FILES_MEDIA_READONLY=no` in the selected host environment, render, reinstall managed units and recreate storage; review any retained native source grants before re-enabling. Do not mount appdata, secrets, Docker config, SSH keys or host /.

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

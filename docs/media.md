# Existing media onboarding

Never rename or move the legacy /movies and /series directories automatically. The examples below use the default layout. For an adopted disk, use the movie, TV and download directories selected in installer step 3 under the same /data mount. Run `make media-validate` before every start. No script formats disks, reorganizes media, changes reserved blocks or recursively changes ownership. Inspect existing IDs and ACLs first; choose compatible PUID/PGID. If permissions genuinely block access, propose a narrowly scoped, separately approved migration rather than running chown -R.

```mermaid
flowchart LR
  QB[qBittorrent] --> I[/data/downloads/torrents/incomplete]
  I --> M[Complete category movies]
  I --> T[Complete category tv]
  M --> RM[Radarr import]
  T --> ST[Sonarr import]
  RM --> LM[/data/media/movies]
  ST --> LT[/data/media/tv]
  M -. same inode hardlink .-> LM
  T -. same inode hardlink .-> LT
  LM --> P[Jellyfin read-only]
  LT --> P
```

Radarr, Sonarr and qBittorrent all mount the **whole same parent** at /data. Never introduce separate /downloads and /movies bind mounts: Docker mount boundaries can break hardlink/atomic rename behavior even with the same underlying disk. Prowlarr only needs its configuration; Jellyfin sees /data read-only. No remote path mapping should be needed with consistent container paths.

The LinuxServer applications use their bundled s6 process supervisor as PID 1. Keep `init: false` for these services; Docker's additional init process prevents s6 from starting. The mount guard uses Docker init independently.

## First setup

1. Create the Jellyfin owner locally at LAN_IP:8096, retaining native authentication. Add movie library /data/media/movies and TV library /data/media/tv. Disable any automatic library-file deletion behavior you do not want. Native remote streaming is separate from Cloudflare; see [remote access](remote-access.md).
2. Set qBittorrent's initial random admin password immediately using private logs/local access. Set incomplete path /data/downloads/torrents/incomplete and completed path /data/downloads/torrents/complete. Create categories movies and tv with their matching complete subdirectories. Use listen port 6881 unless deliberately changing the container setting and firewall. Set a ratio/time seeding policy appropriate to trackers; default cleanup must not delete media.
3. In Radarr set root folder /data/media/movies; in Sonarr /data/media/tv. Enable use hardlinks instead of copy and completed download handling. Add qBittorrent at http://qbittorrent:8080 with native credentials and distinct categories. Retain native authentication/API keys. Set download-client remove-completed behavior off until the seeding/cleanup policy has been tested.
4. Use existing-library import, choosing the existing root folders. Do not trigger a missing-media search or quality upgrade. Keep imported movies/series unmonitored initially if you do not want automatic downloads/replacements. Review profiles, upgrade cutoff and naming before enabling monitoring; no automatic size-reduction/transcoding workflow is supplied.
5. Configure Prowlarr indexers and sync only explicitly selected applications using native API keys and internal service names. No indexer credentials are included. Retain `bazarr` in the host environment's `COMPOSE_PROFILES` to include optional Bazarr in normal media deployment and `homelab-media.service` boot startup. For one-time use, start it with `docker compose --profile bazarr up -d` from stacks/media after mount validation. Subtitle writes are expected, media cleanup is not.

## Additive API setup

After manually changing qBittorrent's initial password, use installer **m > paths**. It verifies the existing media mount, asks for native credentials with hidden password input, reads all categories and library roots, and shows the missing objects. On approval it re-reads the plan, creates only missing `movies`/`tv` categories and Radarr/Sonarr roots, then reads them back. Existing matching settings are no-ops; conflicting category paths stop the whole plan before writes. If interrupted after one creation, rerun to reconcile the remaining objects. Do not edit these settings concurrently with the installer.

Credentials and the temporary cookie travel over stdin to curl inside the selected container; the installer attempts logout on exit. They are never written to wizard state or passed as command arguments. Native API calls do not go through ForwardAuth. Custom nonempty arr URL bases require separate review. The supported qBittorrent endpoints are described in the [upstream WebUI API](https://github.com/qbittorrent/qBittorrent/wiki/WebUI-API-%28qBittorrent-5.0%29).

### Connection and seeding preferences

Use **m > preferences** after the manual initial password change. It shows targeted before/after values for port 6881, fixed port selection, disabled UPnP, common complete/incomplete paths and a reviewed ratio/time policy. The default choice is unlimited seeding; choose limits only after reviewing tracker requirements. Reaching an enabled limit **stops** the torrent; the installer never configures removal/deletion. Existing per-torrent overrides remain unchanged.

Path, temporary-directory or automatic-management changes are refused whenever any torrent already exists, because changing those settings could relocate existing data. Reconcile such existing setups manually without moving media, then rerun. Existing matching paths allow explicitly approved connection/seeding changes. Only selected preference fields are written; Web UI credentials, unrelated settings and torrents remain intact. Inventory changes between review and apply stop the operation.

### Download clients and indexer applications

After `paths`, choose **m > connections**. The installer reads the running Radarr/Sonarr/Prowlarr provider schemas, plans both qBittorrent download clients and both Prowlarr application connections, tests every connection before creating any, and reads back/tests the saved objects. It uses `qbittorrent:8080`, `radarr:7878`, `sonarr:8989` and `prowlarr:9696` on the shared internal network. API keys come from protected native configurations; passwords are hidden session input. It leaves download removal disabled and uses distinct `movies`/`tv` categories.

Matching existing providers retain their IDs and masked credentials. Ambiguous duplicates, different hosts/categories, enabled torrent cleanup or differing Prowlarr sync policy stop reconciliation instead of overwriting existing settings. A partial successful run is resumable: build a new plan and create only the remaining providers. Do not edit application settings concurrently.

Prowlarr uses **Add/Remove Only** (`addOnly`). Creating an application can synchronize already-enabled indexers, which are listed before approval. This native mode can propagate future indexer removals; it is not a permanent no-removal policy. The installer never invokes global force-sync. After configuring/testing a personal indexer, choose **m > sync** to trigger only the two reviewed application providers, then inspect the destination indexer IDs. Synchronization is asynchronous: if readback is pending, use **m > verify-sync** without repeating a write. Indexer categories can differ between movie and TV destinations; each must have at least one compatible mapped indexer.

For nCore, enter your own account details directly into Prowlarr's supported indexer form, complete any personal challenge, test the indexer and review its categories. Credentials, session cookies and passkeys must never be pasted into wizard state, Git or command arguments. If testing fails, check the indexer's native error, account eligibility and current supported authentication method; do not bypass access controls.

The `connections` and `sync` actions do not change global download paths/seeding limits, import libraries, initiate searches or modify torrents. Use the separately reviewed `preferences` or `l` actions for their documented scope. Complete the numbered first-setup steps separately, then record application acceptance with **a**. Root-folder creation registers existing paths; it does not import their contents. Review each existing folder's title/year/series mapping before an **unmonitored** import with search disabled; never use automatic title guesses against the existing collection.

### Bazarr integration

Enable the persistent `bazarr` profile and start the service first. In **c > bazarr**, enter its native administrator API key through hidden input. The installer tests Radarr/Sonarr from Bazarr's network namespace, reconciles both internal connections, enables Hungarian and English while retaining other languages, and adds the `HomeLab Hungarian with English fallback` profile. Existing profiles are preserved in the native update; a conflicting managed profile stops the action. Hungarian is the cutoff language; English is the fallback.

Enabling integrations can activate existing native schedules. Profile creation does not assign it to existing media or select subtitle providers. Use **c > subtitles** separately for a reviewed list of native movie/series IDs; different existing profiles are refused, matching assignments are reused. Choose/test providers in Bazarr, supply a personal account only where required, and assign the profile to explicitly reviewed titles. Check a Hungarian subtitle, an English fallback and the subtitle destination/permissions. Subtitle downloads/writes require that deliberate selection; no broad media permission change is supplied.

## Check hardlinks

Hardlink validation is read-only by default: compare `stat` device/inode/link counts for a **known existing** download/library pair. Matching device+inode and link count at least 2 prove the relationship. Do not assume different filenames imply different data. The controller verifies path/device compatibility without creating a probe. To test an actual import, an administrator may choose a small expendable legal test file outside the existing library and inspect its inode; do not use the real collection as a test fixture.

Delete neither side automatically. After seeding, removal of a torrent/download hardlink leaves the imported library link, but only after you verify the files are linked and the client no longer needs them. Never use destructive rsync or broad recursive deletion against the collection.

## Jellyfin setup and access

Jellyfin runs as a normal media-stack service, with its own configuration/database in `APPDATA_ROOT/jellyfin` and disposable cache/transcodes in `RUNTIME_ROOT/jellyfin-cache`. Application backups include the configuration, but not the cache. The existing media bind is read-only at `/data`. Leave at least 2 GiB free on the configuration filesystem for Jellyfin's startup check, plus space for growing metadata and transcodes.

Finish native owner setup immediately through `http://LAN_IP:8096` or local `https://jellyfin.DOMAIN`. Create a separate non-administrator playback account, disable media deletion for it, and restrict it to the desired libraries. The shipped setup uses native Jellyfin authentication and Quick Connect. Authentik SSO requires a separately reviewed plugin/client integration; an interactive ForwardAuth layer is not placed in front of native client/API traffic.

Add movies at `/data/media/movies` and series at `/data/media/tv`; add legacy paths only when they actually contain the desired collection. Disable artwork/NFO storage beside the media, because the bind is read-only. Start with trickplay/chapter image extraction disabled. Prefer Direct Play before enabling CPU-heavy transcoding. The default memory cap is 2 GiB and the CPU cap follows `SERVICE_CPUS`.

Enter the server address manually in native clients. No discovery UDP ports or DLNA are enabled. Local HTTPS uses Traefik and split DNS; streaming is excluded from the Cloudflare Tunnel allowlist. Authorized Tailscale clients can use the same HTTPS address after their route, DNS and grants are configured. TCP 8096 is deliberately LAN-only. See [remote access](remote-access.md#jellyfin-streaming).

### Remote per-stream bitrate

Use **c > jellyfin** with a hidden native administrator API key to set the desired remote limit (default `JELLYFIN_REMOTE_MBPS=10`). The native value is saved in bits per second and read back. Existing user-specific limits are listed and preserved; inspect them if a user should inherit the global setting. Saving the host value alone does not update Jellyfin: run this action after a fresh setup or restored configuration.

This is a **per-stream** ceiling, not a total upload limit. Two simultaneous 10 Mbps streams can consume about 20 Mbps plus overhead. Verify LAN definitions and Known Proxies, then test actual remote playback and inspect the playback/transcoding dashboard. Successful configuration readback does not prove bandwidth, codec support or transcoding speed.

## Replace an existing Plex installation

Take an application backup before switching source releases. The release installer does this with the installed release so the old Plex container is paused consistently. After updating, stop and remove only the verified old Plex container before starting Jellyfin. Compose does not automatically remove a service that disappeared from its configuration; do not use broad orphan/container pruning.

For the default project and service name, inspect the Compose labels first:

```sh
sudo docker inspect homelab-media-plex-1 --format '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}}'
```

Expect `homelab-media plex`. Then stop and remove that container without deleting bind-mounted data:

```sh
sudo docker stop homelab-media-plex-1 && sudo docker rm homelab-media-plex-1
```

Keep `APPDATA_ROOT/plex` and the backup for recovery. Do not rename `/mnt/plex-media`, change its UUID/mount configuration, move existing libraries or alter their permissions. Plex viewing history and metadata are not automatically imported into Jellyfin. Update existing Kuma monitors and imported n8n workflows separately; source changes do not modify their saved application databases.

From the installed source directory, select the external host environment and run `make prepare` to create Jellyfin's new configuration/cache directories; existing ownership is untouched. Re-render the configuration, reapply the reviewed firewall, and start only the new `jellyfin` service through the controller's Compose wrapper after media mount validation. This avoids restarting unrelated media tools. The already-enabled media boot unit includes Jellyfin automatically; `COMPOSE_PROFILES=bazarr,admin` remains valid.

Add the exact local AdGuard rewrite `jellyfin.DOMAIN -> LAN_IP` before testing HTTPS. Remove the obsolete local `plex.DOMAIN` rewrite after confirming the new route. No public DNS or router change is required for LAN/Tailscale access. The updated firewall removes TCP 32400 access and permits Jellyfin TCP 8096 only from the LAN.

## Optional hardware transcoding

Use **c > acceleration** only after installing/reviewing the host VA-API driver and `vainfo`. It accepts one existing `/dev/dri/renderD<number>` character device, detects Intel/AMD through sysfs and requires a successful DRM `vainfo` codec/entrypoint report. It records the canonical device identity and render GID in external host configuration. No hardware is enabled by default.

After explicit approval, controller media deployment includes `acceleration.yaml`, mapping only that render node and adding its group to Jellyfin's non-root user. The normal guarded systemd media startup uses the same controller, so the override survives recreation and reboot. Deployment fails if the recorded device identity/group changes; reprobe after hardware/driver changes. Raw base-only Compose/Dockge actions do not include this override and are not a substitute for controller deployment.

Recreate media explicitly, then select VA-API (or a verified supported Intel Quick Sync configuration) and only supported codecs in Jellyfin. Check a representative actual transcode, GPU activity and playback speed; host `vainfo` alone does not prove the container driver/codec path. Repeat after reboot. Retain Direct Play where possible. To withdraw device access, set `JELLYFIN_ACCELERATION=no`, recreate media through the controller and disable the native acceleration option. No NVIDIA runtime or Ollama acceleration is implied.

## Reviewed existing-title registration

Installer **l** registers one existing title through the native API after you supply its exact container directory, an existing quality-profile ID and an independently checked **TMDB movie ID** (Radarr) or **TVDB series ID** (Sonarr). It looks up that ID, displays title/year/path for confirmation and rejects ambiguous existing IDs/paths. Only a direct existing title directory under the managed movie/TV root is accepted; symlinks, traversal and separate filesystems are refused. Legacy layouts remain a manual reviewed import; the tool never reorganizes them.

The request explicitly sets the title unmonitored, monitoring mode `none` and every missing/cutoff/movie search flag to false. Sonarr seasons and future items are also unmonitored. The action uses only title creation, not move/rename/delete, manual-download import or search commands. Native metadata refresh and library scanning may run afterward. An exact previously registered unmonitored title is reused; a conflicting monitored record is not silently changed. Readback verifies registration, not correct episode parsing.

Before approval, inspect the existing folder's title/year/edition or series/season mapping. Afterward inspect native file mappings, retain unmonitored state, check the download queue and compare a known download/library inode pair. Use your own profile and naming policy before later enabling monitoring. The automated tests preserve real temporary hardlinks and assert the API request disables searches; actual library parsing still requires this human acceptance.

## Native Jellyfin setup and resume

Use **j > bootstrap** before first use. Enter the native owner name and hidden password, retaining the same credentials after interruption. It first attempts native authentication, initializes only an unfinished owner, verifies administrator policy and completes startup. It never resets a protected owner. A failed existing login requires recovery through the native application.

Use **j > libraries** with a native administrator API key to register `Movies` and `TV` at the common `/data/media/movies` and `/data/media/tv` paths. Existing exact type/path matches are reused; name/path conflicts stop. New libraries disable real-time scanning, internet providers, subtitle/lyrics/metadata writes and automatic chapter/trickplay extraction. No initial refresh is requested. Review provider and scan settings before deliberately scanning; the media bind remains read-only.

Use **j > new-viewer** to create a native viewer for TV/tablet clients. Select exact library IDs, review local-only versus remote access, and choose the final hidden password. Creation initially uses a random private recovery credential, applies the restricted library policy, then sets/verifies the final password. A protected `.pending` file makes interruptions after creation, policy or password writes recoverable with the same inputs. It is removed only after native login succeeds. Existing unrelated accounts are not overwritten; use **j > viewer** to review their policy. Viewer policy disables administration, deletion, download, sharing and remote control of other users. Native playback/remux/transcoding settings are retained. Remote access is a separate explicit choice, not publication.

After **r** pins the actual Traefik address, **j > network** configures only the real LAN CIDR and that one trusted proxy, disabling automatic discovery and UPnP. Existing conflicting subnets/proxies stop the plan. Use **c > jellyfin** for the per-stream bitrate, and review nonzero per-user overrides separately.

Complete acceptance on real clients: fresh owner/viewer login, allowed and denied libraries, TV and tablet playback, Direct Play/remux/transcoding statistics, LAN classification, then a separate remote playback test if enabled. The isolated Docker tests prove native setup and recovery, not physical decoder support, upload capacity or TV compatibility.

## Reviewed batch registration

Use **l > manifest** with an absolute JSON file outside the checkout, at most 1 MiB and 500 mappings. Each entry contains exactly `app`, `path`, `external_id`, `profile`. All mappings are planned before the first write; duplicate IDs/paths and conflicts stop the batch. Each write is rechecked and read back. After interruption, rerun the same manifest: already registered matching unmonitored titles are reused. No title guessing, file moves or missing/upgrade searches are introduced. Follow [the import procedure](manual-steps.md#import-existing-libraries-without-redownload).

**c > subtitles** writes only the selected Bazarr movie/series profile assignments through the pinned native POST endpoint. It recalculates missing subtitles; existing native schedules may subsequently download eligible subtitles. The installer does not call search/scan PATCH actions. Review that consequence before approval. See [provider and subtitle acceptance](manual-steps.md#bazarr-subtitle-providers-and-language-assignment).

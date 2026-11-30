# HomeLab

A home server built on Debian 13 and Docker Compose. It provides Jellyfin and media tools, a browser-based file manager, a dashboard, automation and monitoring. The complete household installation includes Yuvomi and local AI. You choose which applications to publish through Cloudflare Tunnel.

The Bash entrypoint opens an interactive Python installer. It downloads a published GitHub release, prepares the host and starts your selected services. Settings, passwords and application data stay outside the source directory, so source updates do not replace them.

## Start here

For a new server with one disk, an additional media disk, or separate data and media disks, follow the [Hungarian first-installation PDF](output/pdf/homelab-elso-telepites-hu.pdf). Press **n** in the wizard to start or resume the guided installation.

1. Install Debian 13 manually. Disconnect any drives holding existing data before installing the OS on the intended system disk.
2. Set up a non-root administrator, sudo and SSH access. Reconnect the media disk after OS installation.
3. Follow the [installation guide](docs/installation.md) to download and verify the release installer, then run:

   ```sh
   sudo bash install.sh --repo mikovacs/home-lab
   ```

4. Work through the menu: host settings, Docker, existing storage, credentials, identity/DNS, then applications.
5. Prepare the [ttyd SSH credentials](docs/remote-access.md#tailscale-and-private-terminal). Configure the [Yuvomi native provider](docs/family.md) before selecting the family stack. At application selection, accept **household** to install all application stacks including Yuvomi, Ollama/Open WebUI and ttyd. This selection includes Bazarr and Dockge.
6. Use **u** to create named users and select [application groups](docs/users.md), and **e** for [iCloud custom-domain mail](docs/email.md).
7. Finish each application's first-login setup and the [installation checks](docs/installation-checks.md). Enable remote access and scheduled backups only when their setup is complete.

Download the installer from [GitHub Releases](https://github.com/mikovacs/home-lab/releases). The release assets are public and can be downloaded without GitHub credentials.

You need a published release, ext4 storage in one of the supported [layouts](docs/storage.md), and a domain managed through Cloudflare DNS for the supplied HTTPS configuration. Cloudflare Tunnel is optional even when Cloudflare DNS is used for certificates. See [manual OS setup](docs/os-installation.md) and [hardware requirements](docs/hardware.md).

Before reinstalling an existing server, follow [configuration cleanup](docs/reinstall-cleanup.md) and the [reinstallation guide](docs/reinstall-guide.md).

The installer never formats or repairs disks, reorganizes the media library or recursively changes its permissions. Applications can write only to their assigned paths. Jellyfin reads media without write access.

## What you can use

Replace `DOMAIN` with your configured domain. These addresses work after the corresponding stack and local DNS are set up.

| Purpose | Application and address |
| --- | --- |
| Dashboard | Homepage — `https://home.DOMAIN` |
| Server files | FileBrowser Quantum — `https://files.DOMAIN` |
| Movies and TV | Jellyfin — `https://jellyfin.DOMAIN`; [library setup](docs/media.md) |
| Media management | Radarr, Sonarr, Prowlarr and qBittorrent and Bazarr |
| Family calendar, shopping and chores | [Yuvomi](docs/family.md) — `yuvomi.DOMAIN` at home and away |
| Accounts and MFA | Authentik — `https://auth.DOMAIN` |
| Automation | n8n — `https://n8n.DOMAIN` |
| Availability | Uptime Kuma — `https://status.DOMAIN` |
| Host metrics | Beszel — `https://monitor.DOMAIN`; host agent setup required |
| Local DNS | AdGuard — `https://adguard.DOMAIN` |
| Administration | Private Dockge and SSH-based web terminal |
| Local AI | Ollama and Open WebUI — `https://ai.DOMAIN` |
| Backups | Restic on the host, with optional systemd timers |

New wizard installations use FileBrowser to inspect the Compose stack files and the configured personal and shared directories read-only. Choose **f > media** to add the existing media and downloads after verifying their mount. [File management](docs/management.md)

For a household owner, assign `homelab-admins` in **u** and complete native owner setup for applications with separate accounts. Use individual application groups for other users. [Account and permission guide](docs/users.md)

For remote use, publish the selected media tools and `auth` through Cloudflare Tunnel. Use Tailscale for Dockge and ttyd. For VPN-free Jellyfin playback, use a DNS-only record and forward WAN TCP 443 to the dedicated Traefik listener on LAN TCP 9443. This requires reachable public IPv4. [Remote setup and playback checks](docs/remote-access.md)

## Everyday use

Use the installer menu for setup and source updates. For maintenance commands, run from the installed source directory and select the same host settings:

```sh
sudo env HOMELAB_ENV_FILE=/etc/homelab/host.env make status
sudo env HOMELAB_ENV_FILE=/etc/homelab/host.env make logs STACK=storage
sudo env HOMELAB_ENV_FILE=/etc/homelab/host.env make backup
```

See [daily operation](docs/operations.md) for starting and stopping stacks, reboot behavior and logs. Enable the installer’s mount-dependent boot units for the selected media, FileBrowser, Homepage and AI stacks.

Backups include application state, configuration and secrets. They **do not include personal/shared files, media, downloads or AI model weights**. See [backup](docs/backup.md) before relying on them, and keep the [recovery guide](docs/disaster-recovery.md) and backup password available off the server.

## Documentation

| Task | Guide |
| --- | --- |
| Install or resume setup | [Installation](docs/installation.md) |
| Understand paths and settings | [Configuration](docs/configuration.md), [storage](docs/storage.md) |
| Set up DNS, HTTPS and login | [Networking](docs/networking.md), [authentication](docs/authentication.md) |
| Use applications | [Files and dashboard](docs/management.md), [media](docs/media.md), [automation](docs/automation.md), [monitoring](docs/monitoring.md), [AI](docs/ai.md) |
| Access the server remotely | [Remote access](docs/remote-access.md) |
| Maintain and recover | [Operations](docs/operations.md), [releases](docs/releases.md), [backup](docs/backup.md), [recovery](docs/disaster-recovery.md), [troubleshooting](docs/troubleshooting.md) |
| Understand or change the implementation | [Architecture](docs/architecture.md), [security](docs/security.md), [development](docs/development.md), [image sources](docs/images.md) |

## Repository layout

- `install.sh`: public entrypoint.
- `scripts/`: host setup and Python installer/controller.
- `stacks/`: Docker Compose modules and optional overrides.
- `config/`: systemd units and configuration templates.
- `docs/`: setup and operating instructions.
- `tests/`: automated checks and opt-in Docker tests.

CI checks the source and packages releases. It never deploys the server.

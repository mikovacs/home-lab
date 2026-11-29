# Users and application access

Run identity provisioning in installer step 7, then use **u** once for each named user. Enter username, exact email, initial password through hidden input, and comma-separated group names from the displayed catalog. Repeat **u** to change access later. Review before/after membership before applying. This manages Authentik identities, not Linux accounts. The host service UID/GID and SSH administrator are separate.

New accounts remain disabled without group access until their initial password is set successfully. An interrupted creation can be resumed with the same username, email and intended password. Existing active accounts keep their passwords, MFA and unrelated groups. Selected managed groups replace previous managed membership; `none` removes all managed groups. Disabled unrelated accounts, service accounts, superusers, duplicate identities and email changes require manual review. The installer does not delete accounts or reset recovery accounts.

| Group | Access granted |
| --- | --- |
| `homelab-admins` | All managed proxy/native application gates, Files administrator; Radarr's single native OIDC identity remains a separate constraint |
| `homelab-users` | Homepage, Kuma and Files login; normal Files accounts still require explicit folder scopes |
| `radarr-users` | Radarr proxy only; configure the same user's email with **o > radarr** for native OIDC |
| `sonarr-users` | Sonarr proxy; native account/API credentials remain separate |
| `prowlarr-users` | Prowlarr proxy; native credentials remain separate |
| `torrent-users` | qBittorrent proxy; native credentials remain separate |
| `bazarr-users` | Bazarr proxy when the optional service is enabled |
| `monitor-users` | Beszel proxy on the private network; native account remains separate |
| `automation-users` | n8n proxy; native Community account remains separate |
| `ai-users` | Open WebUI proxy/native OIDC; requires explicit AI activation |
| `family-users` | Tribu native OIDC; household invitation and role are managed inside Tribu |
| `media-users` | Reserved legacy group; grants no application access |

For a named HomeLab owner such as `mikovacs`, choose `homelab-admins`. This group is deliberately not an Authentik superuser group and does not grant SSH, Dockge/basic-auth credentials or native application ownership. Keep `akadmin` as the separate identity recovery administrator. For a family member who needs only Tribu, choose `family-users`. For Files and Tribu together, choose `homelab-users,family-users`, then configure their Files scope and household membership. Do not grant `homelab-admins` just to fix a single application login.

New installations receive the application-specific groups during step 7. Existing installations must rerun identity provisioning to add the new empty groups and bindings before **u** can use them. Existing users gain no new memberships automatically. Unexpected bindings still block reconciliation. Do not edit an immutable installed release in place; update through the release workflow first.

## Adding or changing a user

1. Choose a unique username and stable email. Native applications may link accounts by email or identity subject; changing email or rebuilding Authentik can create a new native identity.
2. Use **u** and select only required groups. Keep a private access roster in your password manager: username, email, groups, native accounts and recovery owner. Passwords never belong in the roster file or Git.
3. Sign in to Authentik, enroll MFA and retain recovery material. Deliver initial credentials privately; users should change their initial password.
4. Configure native access: **o** providers, **f > scopes** for normal Files users, **j > new-viewer** for Jellyfin, and a Tribu household invitation/role. Authentik membership alone does not create Jellyfin or n8n accounts or assign a Tribu household.
5. Test each intended application and at least one denied application in fresh browser sessions. Radarr has two gates: `homelab-radarr` proxy and `radarr-oidc` native login. Its configured native OIDC supports one selected user, not every member of `radarr-users`.
6. When withdrawing access, remove groups with **u**, then revoke existing Authentik sessions and native sessions/tokens in their respective applications. Review native passwords, mobile/DAV/display tokens, shared links and API keys too. Removing an SSO group does not revoke an already-issued native session or recovery login.

The catalog lists the repository's supported groups. For a custom group, create it without superuser status or parent groups and review every intended application binding separately. It grants no access by its name alone. The installer retains unrelated memberships and rejects unexpected managed application bindings; use the supported catalog unless deliberately maintaining custom policies.

See [authentication](authentication.md), [Files access](storage.md), [Tribu membership](family.md) and [mail setup](email.md).

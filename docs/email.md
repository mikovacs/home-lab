# Outgoing mail through iCloud

Use an existing sender address on your iCloud custom domain, for example `homelab@YOUR_DOMAIN`. First finish Apple's domain verification and create that address in iCloud Mail. Keep its MX, SPF, DKIM and verification records during a HomeLab reinstall; these belong to mail hosting, not the tunnel. Confirm that sending from the address works in iCloud Mail before configuring applications.

Use `smtp.mail.me.com`, port `587`, SMTP authentication and STARTTLS with certificate validation. The login is the full iCloud Mail account address, which can differ from the custom-domain From address. Generate an Apple app-specific password; never use the main Apple account password. See [Apple's SMTP settings](https://support.apple.com/en-ie/102525). Test the actual custom-domain sender: successful authentication alone does not prove that Apple accepts that From address.

## Authentik

1. Prepare private secrets through the installer, then choose **e**. Enter the iCloud login, custom-domain sender and app-specific password through hidden input.
2. Review the sender/login and save. Settings live in `SECRETS_ROOT/authentik-email.env` with mode 0600. Both identity server and worker load the optional file; neither the host environment nor Git contains the password. Existing differing settings stop instead of silently rotating credentials. For deliberate rotation, privately back up the file and edit the exact values while retaining mode 0600.
3. Recreate identity explicitly with the selected host environment: `sudo env HOMELAB_ENV_FILE=/etc/homelab/host.env make deploy-identity`. Adjust the path to your actual host environment. Saving in **e** alone does not restart services or send mail.
4. Send an explicit test from the running worker: `docker exec homelab-identity-worker-1 ak test_email YOUR_RECIPIENT`. Verify receipt, From address and spam placement. Follow the [version-matched Authentik email guide](https://version-2026-8.goauthentik.io/install-config/email/).
5. Check recovery/invitation Email stages use global settings, or review their separate SMTP configuration. SMTP setup does not create a recovery flow or prove that invitations work; test the intended user flow separately. Keep an independent recovery administrator and offline MFA recovery material.

## Kuma and other applications

Use **k > icloud** with the native Kuma owner. Select the exact monitor IDs, the custom-domain sender, recipient, iCloud login and app-specific password. The installer tests the notification before saving it and assigns it only to the selected monitors. Kuma stores its credentials in its protected application state and backups. It uses its native SMTP transport with certificate checking and STARTTLS negotiation on port 587. Verify inbox delivery and a controlled failure/recovery on a selected monitor. A successful SMTP response is not proof of inbox delivery.

Existing Resend notifications remain available through **k > resend** for adoption. When migrating, verify the iCloud notification, then disable the old notification on the intended monitors in Kuma to avoid duplicates. Revoke an obsolete Resend key only after checking that no other application uses it.

n8n, Yuvomi or other native applications do not inherit Authentik SMTP settings. Configure any supported native email feature separately with the same reviewed SMTP values, preferably using a separate app-specific password per application. Yuvomi can display invitation links directly. Configure native SMTP for invitation and password-reset email. No local mail server or inbound SMTP port is needed. Apple mailbox limits still apply; use this for personal HomeLab notifications and review delivery failures.

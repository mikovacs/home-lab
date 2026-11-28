# Optional local AI

AI is absent from deploy-core and deploy-all. Ollama and Open WebUI have no Docker automatic restart and no public API port. After AI onboarding, explicitly enable `homelab-ai.service` in installer step 11 for guarded boot startup after data-mount verification. Ollama storage is on the UUID-verified secondary drive; WebUI database/config is on the primary drive. n8n and Ollama share a dedicated AI bridge; additional trusted apps can join it explicitly. CPU-only inference is the shipped mode. The installer runs `ollama pull` only after explicit model-name/download approval in **i > model**; ordinary deployment and tests never download models. Image layers may include model assets. Check the embedding and auxiliary-model download settings before enabling document features.

## Resources and models

Before `make deploy-ai`, run preflight and assess available RAM after core/media load. The controller requires at least 7680 MiB (7.5 GiB) of OS-visible physical RAM. This allows up to 512 MiB of reserved memory on an 8 GiB host; requiring a full 8192 MiB of Linux `MemTotal` incorrectly rejects such hosts. Swap does not count. This is only a minimum gate; available memory and the model working set must also fit. Preflight uses the same threshold. AI_MEMORY defaults to 4g and AI_CPUS to 2; WebUI adds up to 1g by default. One loaded model and one inference at a time limit contention. A memory limit can still cause model OOM within the container; it does not make an oversized model fit. Stop AI if host swapping or Jellyfin latency increases.

For a constrained 8 GiB host with roughly 4.4 GiB available after existing applications have started, begin with `AI_MEMORY=2g`, `AI_CPUS=1` and `WEBUI_MEMORY=1g` in the external host environment, and a small 0.5–0.6B quantized model with a short context. These limits are a trial budget, not reserved RAM or a performance guarantee. Leave headroom for the host and workload spikes, measure while Jellyfin and other normal workloads run, and increase limits or model size only after reviewing those measurements. Do not enable document indexing or additional models during the initial inference test.

Suggested **classes** after inventory: 0.5–1.5B instruct Q4 for constrained systems with several free GiB; 3B Q4 only when more headroom remains; 7–8B models generally need substantially more RAM and patience on an older mini PC. Choose a currently maintained model and review its individual license before a manual `docker compose exec ollama ollama pull <reviewed-model:tag>` from `stacks/ai`. Model tags and performance change; no particular download or token-per-second claim is implied. HDD model loading will be slower; CPU decode speed depends strongly on unknown CPU instruction support.

Use **i > budget** to save a reviewed CPU/memory budget in the external host environment for the next explicit deployment. Use **i > model** for an explicitly tagged model: approve download separately from the installed-model check and harmless inference test. Refusing download still allows testing an already installed model. A successful response is not an assessment of language quality or workload capacity.

## First administrator login

Open WebUI has signup disabled. Keep the tunnel disabled during first-owner setup. Changing `ENABLE_SIGNUP` alone can be ignored by stored application settings; do not edit the recorded release to bootstrap an owner.

Prefer **i > bootstrap**: it checks that the native user table is empty, collects a hidden owner password, writes a managed 0600 temporary file outside the checkout and recreates only WebUI with the shipped bootstrap override. Existing accounts and conflicting bootstrap files are never replaced. Verify native login, then use **i > cleanup** to remove only the managed credentials and recreate ordinary WebUI. Cleanup can be retried if recreation was interrupted after file removal.

Manual fallback using an external bootstrap override (adapt paths to your host):

1. Copy `stacks/ai/bootstrap.example.yaml` to `/etc/homelab/webui-bootstrap.yaml`, mode 0600.
2. Create `SECRETS_ROOT/webui-bootstrap.env`, mode 0600, containing `WEBUI_ADMIN_EMAIL` and `WEBUI_ADMIN_PASSWORD` as one unquoted `KEY=value` per line. Choose a unique password of at least 14 characters, without line breaks. The override uses raw env-file parsing to preserve literal `$` and `#` characters.
3. From the source directory, run:

   ```sh
   sudo docker compose --env-file /etc/homelab/host.env -f stacks/ai/compose.yaml -f /etc/homelab/webui-bootstrap.yaml up -d --force-recreate --wait webui
   ```

4. Verify the native administrator login locally. Remove only those two temporary bootstrap files, then run `sudo env HOMELAB_ENV_FILE=/etc/homelab/host.env make deploy-ai` to recreate the ordinary service without bootstrap credentials. Keep signup disabled and confirm the stored UI setting before remote publication.

The [pinned startup code](https://github.com/open-webui/open-webui/blob/v0.13.5/backend/open_webui/main.py) creates this administrator only when no user exists; it does not reset an existing account. Confirm the first login before enabling access for other users. A persistent WEBUI_SECRET_KEY is exported from its protected file by the entrypoint. ForwardAuth gates the UI; native session/user roles still apply. The ordinary service enables persistent OAuth configuration so an administrator can save native OIDC settings in the application database without retaining the bootstrap override. Use **o > ai** to provision the restricted confidential Authentik provider and save its credentials outside source. Then use **i > oidc** with a native administrator bearer token (session-only hidden input). Obtain this token from your own authenticated WebUI session; do not paste it into chat, shell history or logs. The action uses `/api/v1/auths/admin/config/oauth`, preserves unrelated settings and refuses an existing conflicting provider. Its pinned contract is the [native admin API](https://github.com/open-webui/open-webui/blob/v0.13.5/backend/open_webui/routers/auths.py).

Set the default new-user role to **pending** before this action. OAuth signup is limited by the Authentik provider's group bindings, with additional manual approval in WebUI. Automatic email-based account merging and role/group mapping are disabled, and automatic OAuth redirection stays off to retain the separate native recovery owner. Existing owner email collisions are not merged automatically. Complete fresh allowed/denied-user tests and verify persistent settings after recreation; see [authentication](authentication.md).

## Internal API and documents

Ollama native endpoint: http://ollama:11434/api; OpenAI-compatible endpoint: http://ollama:11434/v1. No API authentication is supplied by Ollama on this bridge, so attach only trusted workloads. n8n may use HTTP Request with a manually selected installed model. Do not route the model API through Cloudflare or publish it for unauthenticated access.

RAG: select a small licensed embedding model after measuring RAM/disk, keep document sources explicitly scoped, and use Open WebUI's supported knowledge features. Index only expendable test documents initially. Uploaded documents and WebUI state need backup; recreate embedding/model weights when appropriate. Agent/MCP experiments belong in isolated optional applications with scoped credentials, no Docker socket, no automatic host shell execution and read-only media. Do not grant an LLM write access to the existing library.

## Optional acceleration

For hardware acceleration, detect the actual Intel/NVIDIA/AMD device and supported backend first. Do not assume Intel /dev/dri means Ollama support. Follow current upstream requirements for the chosen backend, preserve memory caps and document any device/runtime override with the host configuration. Jellyfin GPU support is independent from Ollama backend support.


When `ai-oidc.json` has been activated, controller AI deployment and guarded boot wait for the exact local Authentik AI discovery document with HTTPS certificate and issuer verification. Tunnel/public DNS must not satisfy this local dependency. A missing or mismatched discovery response blocks startup rather than treating an old browser session as readiness.

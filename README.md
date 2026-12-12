# Fleet model router

Give chat clients one OpenAI-compatible base URL for several inference servers. Clients select a public model name. LiteLLM translates it to the upstream model ID and picks the least-busy deployment in that group. The example works with different model families and with CPU or GPU workers.

| Public name | Example deployments | Capacity |
| --- | --- | --- |
| `chat-standard` | Two workers serving the same model and profile | Two concurrent chats |
| `chat-fast` | One faster worker | One concurrent chat |

Run one proxy process so all clients share its view of in-flight requests. Send traffic through the proxy for that accounting to be accurate. Each physical slot belongs to one group in this example. Choose groups by the model, context length, supported tools and inference settings your callers expect. For different model families, use explicit names such as `family-a-standard` and `family-b-fast`. Your application also needs concurrent job slots to use both workers.

## Local setup

Requires Python 3.12 and existing upstream chat servers. Set each base URL to the OpenAI-compatible upstream endpoint, including `/v1`. Use the `openai/` provider prefix on its model ID. Each upstream can use its own API key. The example value `local` is for servers that accept a placeholder.

Start in a fresh checkout.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
umask 077
mkdir -p .local-credentials
cp examples/router.env.example router.env
printf 'LITELLM_MASTER_KEY=sk-%s\n' "$(openssl rand -hex 32)" >> router.env
openssl rand -hex 32 > .local-credentials/fleet-client-key
```

Edit `router.env` for your backends. Start the proxy in that shell.

```sh
set -a
. ./router.env
set +a
export CREDENTIALS_DIRECTORY="$PWD/.local-credentials"
export LITELLM_LOCAL_MODEL_COST_MAP=True LITELLM_TELEMETRY=False
.venv/bin/litellm --config config.yaml --host "$FLEET_BIND" --port "$FLEET_PORT" --num_workers 1
```

Use a second terminal for the client.

```sh
export OPENAI_BASE_URL=http://127.0.0.1:4000/v1
export OPENAI_API_KEY="$(cat .local-credentials/fleet-client-key)"
curl -fsS -H "Authorization: Bearer $OPENAI_API_KEY" "$OPENAI_BASE_URL/models"
curl -fsS -i "$OPENAI_BASE_URL/chat/completions" \
  -H "Authorization: Bearer $OPENAI_API_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"chat-standard","messages":[{"role":"user","content":"Say hello."}],"max_tokens":16}'
```

Check the `x-litellm-model-id` response header to see which deployment answered. Streaming uses the same endpoint with `"stream": true`. The client key authorizes model discovery and chat completions. The router reads its separate master key from the service environment. Response caching is disabled at the router. Upstream servers control their own KV, prompt retention and logging.

## Linux service

Install the checkout and its virtual environment at `/opt/fleet-router`, readable by the service. Install your populated `router.env` and client key as root with mode `0600` at `/etc/fleet-router/router.env` and `/etc/fleet-router/client-key`. Install the included unit under `/etc/systemd/system/`, then run `systemctl daemon-reload` and `systemctl enable --now fleet-router`. The unit reads the client key through systemd credentials and listens on the configured bind address.

For LAN clients, select a private bind address and restrict access to the intended network. Use TLS or an authenticated encrypted tunnel when the transport must protect bearer tokens. For loopback-only backends on other hosts, forward their ports over SSH with verified host keys and point the router at the local forwarded ports. Keep live host inventories, keys and endpoint credentials outside the public checkout.

[LiteLLM routing documentation](https://docs.litellm.ai/docs/routing)

## Verify the installation

Run `.venv/bin/python tests/smoke.py` to start an isolated proxy with three mock workers on temporary loopback ports. The check lists the public aliases, rejects invalid client credentials, sends a request to a second model family, and holds one chat open until the other standard worker receives a concurrent request.

### Forwarding client cancellations through a local worker pool

Set `general_settings.cancel_on_disconnect: true` in the LiteLLM configuration. This also forwards a disconnect while the worker is waiting to send its first response headers. In the private wallet rehearsal, a request reserved credit and reached an occupied worker queue. Closing the Responses client released the reservation with zero model executions, zero posted charges and zero pending reviews.

A relay in front of a worker can keep the worker generating after the API client disconnects. For a Linux HTTP/1.1 pool that owns both connections, wrap the upstream request and response copy in `pool_relay.cancel_on_disconnect(downstream_socket, upstream_socket)`. Start watching before waiting for response headers so an interrupted prefill can stop too. A disconnect shuts down the worker socket. Keep the slot unavailable until its health probe confirms it is idle. This applies to full-duplex clients such as LiteLLM. A caller deliberately half-closing its sending socket also signals cancellation.

The local pool adapter is shown in [the integration patch](examples/local-pool-disconnect.patch). Apply it to the matching pool gateway, install `pool_relay.py` next to the gateway, and run `python3 -m unittest discover -s tests -p test_pool_relay.py`.

### Select a host and processor

The [Qwen4 group map](examples/qwen4-worker-groups.json) gives nine names to fourteen existing deployment slots. Each slot belongs to one CPU or GPU group. Use a dedicated fleet configuration, as the generator excludes unlisted slots. Generate a private router configuration with `python worker_groups.py EXISTING.yaml examples/qwen4-worker-groups.json CANDIDATE.yaml`. The command requires the deployment IDs in the existing router to match the manifest.

A trusted gateway forwards the selected group name unchanged and sets a required LiteLLM tag, for example `"metadata":{"tags":["&qwen4-llm-49-cpu"]}`. Verify the returned `x-litellm-model-id` against the selected group's deployment IDs. Each R730 group can use any one of its member slots. A busy group returns 429. The private worker model parameter identifies the loaded weights and is separate from the routing name.

For a group running a signed PCC checkpoint endpoint, set `"checkpoints": true` in that group's private manifest. The generator then sends the exact group name to the worker under the OpenAI-compatible provider. Rewriting this name changes the signed input. Enroll only endpoints that accept the group ID and authenticate the dispatch. Existing groups keep their configured backend model IDs.

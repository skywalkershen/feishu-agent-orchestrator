# Outcomes and interface v1

The implementation may use a Feishu web app, mini program or another authenticated view. A tenant-specific backend, a particular design kit, Python, SSH, a public domain and a VPN are optional. Keep the service usable when a second machine is offline.

## Invariants

- Verify authenticated owner and tenant on the server. Limit notifications to the same owner in a direct chat. Default deny groups, forwarded links without authentication, and unregistered devices. The bot never receives a general shell.
- Keep device enrollment separate from work delivery. Register a public device fingerprint through an admin-only channel. Use independently revocable credentials for each installation. Bind each claim, answer and file token to the target device, owner and conversation. Never use a client-supplied path or command.
- Index projects and recent chats with device, provider, state, last activity and freshness. Enable device filters and global search. Unknown, stale, queued, running, waiting for input, completed, failed and interrupted have distinct meanings. Never infer success from elapsed time.
- Use a continuous virtualized timeline, stable scroll anchors, expandable progress, per-turn lookup, sanitized rich text and inline media. Omit private reasoning and tool payloads. Do not replace the reader with a PDF.
- Send text and links, with optional attachments. Bind steer/stop and question responses to an active turn and a current question ID. Distinguish acceptance, delivery and execution. Reuse a request ID after ambiguous network failure. Persist deduplication before side effects.
- Isolate control from media. Resolve only references from that conversation under approved roots. Stream with ranges or bounded chunks. Enforce quotas and expire cached uploads within 24 hours. A recalled message alone cannot prove storage deletion.
- Notify only for final success, failure or input required. Deduplicate by device, conversation, turn and event. Redact previews. Require explicit opt-in for thumbnail uploads. No progress alerts.
- Provide reconnect, health and expiration information, explicit revocation and a recovery route when the desktop is idle. Never promise perpetual login if the provider can require human reauthentication.

## Default Feishu transport

The registered mobile app sends JSON to its own POST /api/orchestra using a Feishu login, a server-side owner check and per-user database policies. No host credential belongs in the link or browser. The coordinator and the remote devices initiate outbound requests to separate scoped routes POST /openapi/orchestra-host and POST /openapi/orchestra-node. Keep the host proof private. Treat the node API key as transport access only. A separate device secret, enrollment and owner approval are required. An expiring SQL mailbox delivers each claim at most once. The coordinator owns durable work state. Inspect the existing task on ambiguous writes. Only the local coordinator uses a loopback listener. See [setup](cloud.md).

## Standalone transport

The shipped host uses /join with a one-use invitation and fingerprint approval, then /worker with a per-device secret over authenticated HTTPS. See orchestra_store.py for waiting, claimed, done and unknown transitions. A worker returns the previous receipt before accepting work. Only the owner browser can use /api. A stdio plug-in receives one JSON job on stdin and returns one JSON object on stdout. Implement watch, history and submit as in tools/fixture_agent.py. Supply stable per-turn roundKey values, exact user text and a distinct final response role. Mark non-final messages as 进度. A command returning queued is not a final result. Do not send history with missing turn correlation as a successful result.

## Optional legacy transport for independent backends

Use a separate HTTPS POST /openapi/worker gateway bearer per installation. Send JSON {secret,lane,id?,answer?}. Hash the 32-byte secret's lowercase hexadecimal text with SHA-256 to obtain the public device ID. A probe {secret,probe:true} must authenticate without claiming a job. Never log bodies. The gateway must reject access to administrative routes.

An authenticated poll returns {jobs:[{id,request}]} or {data:{jobs:[]}}. Each request is a JSON string with kind, device, optional chat and operation fields. The response is a gzip JSON document encoded in base64 as answer in the next poll. Limit to one leased item per poll, reject cross-device answers, drop expired writes and remove consumed payloads. Use a short TTL and periodic cleanup. Persist only minimal enrollment metadata.

| kind | input | output |
|---|---|---|
| watch | since, optional chat | mark, rows on change. Each row has id, pid, project, title, arch, time (seconds), state, status, queued |
| history | chat, optional before | messages with id, role, text, ts (ms), current, roundKey, refs. Include older, assets, state and turn |
| create | action projects, or start with pid, revision, request UUID, title and text | Owner-authorized projects or a new Chat ID and delivery state. Resolve paths locally. Never replay an uncertain creation under a new ID. |
| submit | chat, request UUID, mode queue, text | ok, delivery queued or reason. Do not retry an uncertain write under a new ID |
| files / file | chat and optionally token, offset | approved metadata or total, mime, bytes in base64. Reference chunk size 384 KiB |
| rounds | chat | array of n, key, ts, title, status |

Custom stdio providers read one job as JSON on stdin and emit only the result object as JSON on stdout. Pin the executable locally. Never execute strings supplied by the network. Implement durable write deduplication inside each provider. The Linux desktop adapter has separate media polling and enables files only by explicit opt-in. The reference defaults to read-only. Expiry fields are optional for older gateways. If supplied, use one positive, finite epoch value in seconds or milliseconds. Reject conflicts, elapsed times and malformed values before triggering a side effect. A row with canSubmit=false stays read-only even on a writable device.

## Respond to a live request

Connect the adapter to a real waiting request in the original agent. A queue-only adapter must not offer permission decisions. An expired request stays expired. Do not silently change a failed live response to a new queue entry.

1. Include a fresh opaque `replyKey` in the watched row when the waiting request changes. Return `state=needsInput`. Return `history.question` with `mode=direct`, matching `turn`, single-use `key`, optional epoch-seconds `expires`, `kind=input` or `permission`, and a list of `items` with `id`, `title`, `options` and optional `detail` and `choiceOnly`. Do not display a raw tool request as untrusted Markdown. Never use a text answer to authorize a command.
2. Accept `submit` with `mode=direct`, the device, chat, turn, question key, client request UUID, empty text/files and the exact keyed `answers`. Validate original ownership, expiry, adapter permissions and each choice. Return `delivery=answered` only after the waiting callback consumes it. If delivery is unclear, retain the same request ID. Deduplicate successful retries. Track tool execution separately.
3. The optional Python reference uses `live_reply.wait` in the original handler, inside one private profile directory. Supply a validity check for cancellation or turn changes. Read the current prompt through `pending` and hand answers to `submit`. Timeout removes the pending request. Hooks must yield to the native client on missing support. Explicitly scope decisions to one request, review hooks locally, and keep privileged prompts out of ordinary group messages.
4. In a writable WorkBuddy or Antigravity CLI profile, set `liveReplies` to true and restart the worker. Register `python3 -I -B /absolute/path/to/scripts/agent_question.py` as an ordinary question tool in a compatible host that inherits the worker's environment. Send a JSON object on stdin, for example `{"title":"Which test suite?","options":["Unit","All"]}`. Read one JSON line with `answer` or `error`. This optional tool runs only inside a worker-launched CLI and cannot resolve that vendor’s own approval dialogs. Keep Cursor read-only. For custom stdio, implement the same request/receipt contract in the adapter.
5. Verify in a dedicated session. Test mismatched device and turn, duplicate UUID, declined access, expiry and lost acknowledgements. Verify the original agent actually uses the selected answer and that the queue depth does not increase.

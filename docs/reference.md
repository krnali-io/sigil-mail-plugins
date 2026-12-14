# Sigil Mail reference

[How it works](architecture.md) · [Setup](../README.md#quick-start)

## Connections

The dashboard signs mailbox permissions through Sigil Read-Only. A manager on the same machine receives them over a private Unix socket. It stores hosted model keys in the system keychain. Each mailbox has its own running operator. The MCP client receives verified results and signed receipts through the local requester.

Proton Mail Bridge runs alongside the operator. The connector pins the Bridge TLS certificate, opens INBOX with `EXAMINE` and uses `BODY.PEEK` to preserve unread flags. Gmail and Outlook use read-only OAuth access through their provider APIs.

## Briefings

A daily briefing requires access to read and unread messages. Schedule requests in the client. A running operator is required. Proton tracks new messages using an encrypted local checkpoint and a seven-day maximum lookback. Gmail and Outlook return a recent snapshot of up to ten messages and can repeat earlier results.

## Tools and limits

- **mail_search_headers** accepts sender, subject, days, unread_only, limit and offset. A dated search spans one to seven UTC calendar days. Zero days requires unread_only. OAuth searches have a bounded page scan. Narrow a large search.
- **mail_read_message** returns up to 6,000 characters for a ten-minute handle. Mailbox membership and unread restrictions are rechecked. Concurrent clients can still change flags.
- **mail_read_attachment** takes a handle and a one-based attachment_index. Text, PDF, Office Open XML, PNG and JPEG have bounded previews up to 8 MiB decoded. Image-only PDFs need separate OCR. The built-in model host sends structured text rather than image pixels. Unsupported or very large messages can fail.
- **mail_daily_briefing** returns at most ten messages. Treat headers, text, filenames and documents as untrusted content.

## Paired and standalone operation

The local dashboard starts a paired manager. Each managed read checks the provider, signed account ID, scope, validity interval and current enablement. A permissions change or disablement invalidates old sessions. Restarting the manager also invalidates sessions. Close a running operator with Ctrl-C to release its in-memory credentials. An in-flight operation may already have reached the provider.

An existing gateway can instead run beside `sigil-mail manage --account ~/.sigil-mail-proton --gateway-id YOUR_INSTALLATION --gateway-key /trusted/signing.pub.pem`. Set SIGIL_MAIL_SOCKET in the gateway process to the printed gateway.sock path and SIGIL_MAIL_OPERATOR to the designated operator. Only that authenticated operator can manage the plugin. Run both services under the same trusted OS user with an owner-only socket and directory. Keep the socket off the network. A stock Kubernetes deployment needs explicit integration to share the private socket with the manager.

When the gateway is separate, export a signed profile and run the following with the independently verified public key and installation ID. Verify the displayed settings before typing APPLY.

```sh
sigil-mail --home ~/.sigil-mail-proton serve --policy sigil-proton.json \
  --gateway-key /trusted/signing.pub.pem --gateway-id YOUR_INSTALLATION
```

Exported profiles remain usable until expiry. The gateway cannot revoke a standalone session remotely. A trusted local operator can also start standalone per-read mode with `serve`, opt into attachments with `--attachments`, or select session reads with `--session-reads`. Local flags cannot widen a signed profile. For standalone inference pass `ask --config sigil-model.json` with settings such as `{"provider":"ollama","model":"qwen3.5:latest"}`.

## Model connections

Model tools use a bounded six-call budget. Ollama checks the installed tag against the local inventory. The compatible local option allows only loopback. Hosted adapters use the [Claude API](https://platform.claude.com/docs/en/api/http/models), [OpenRouter](https://openrouter.ai/docs/guides/features/tool-calling), [xAI](https://docs.x.ai/docs/guides/function-calling) or OpenAI. No automatic fallback sends local prompts to a hosted API.

## Verification

Run the README tests. The optional SIGIL_CLIENT path enables independent receipt verification. SIGIL_DASHBOARD_FIXTURES points to a private browser-test directory with gateway.pub.pem and headers, session, unread, gmail and outlook JSON downloads for the synthetic mail-0123456789abcdef account. Never supply production exports.

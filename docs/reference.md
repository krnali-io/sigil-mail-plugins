# Sigil Mail reference

[Install](../README.md#install) · [First read](setup.md) · [Permissions](architecture.md)

## Multiple mailboxes

Use one folder per account. To add Gmail, stop the dashboard and run both commands.

```sh
sigil-mail --home ~/.sigil-mail-work init --provider gmail --client-id YOUR_GOOGLE_CLIENT_ID
sigil-mail dashboard --account ~/.sigil-mail --account ~/.sigil-mail-work
```

Save permissions and start a fresh session per mailbox. For the second inbox use `sigil-mail --home ~/.sigil-mail-work serve --managed` and MCP arguments `["--home", "/absolute/path/to/.sigil-mail-work", "stdio"]`.

## Read tools

| Tool | Limits |
| --- | --- |
| `mail_search_headers` | Filter by sender, subject or unread status. Search 1–7 UTC calendar days. Use `days=0` only with `unread_only=true`. Page with `limit` and `offset`. |
| `mail_read_message` | Use the search result handle within 10 minutes. Sigil rechecks inbox and unread status. Up to 6,000 characters. |
| `mail_read_attachment` | Pass the handle and `attachment_index`, starting at 1. Supports text, PDF, Office Open XML, PNG and JPEG up to 8 MiB decoded. Scanned PDFs need separate OCR. |
| `mail_daily_briefing` | Up to 10 messages. Requires message text and access to read and unread mail. |

Proton tracks new messages using an encrypted local checkpoint and looks back up to seven days. Gmail and Outlook return a recent snapshot, so messages can repeat. Narrow large searches if you hit the provider scan limit.

## Models

The built-in client makes up to six tool calls per question. It shares extracted text only. Local models use loopback with no hosted fallback.

Linked mailboxes share one model. Hosted keys use macOS Keychain or Linux Secret Service. Verification may need permission to list models.

```sh
sigil-mail connect --provider claude
sigil-mail status --provider claude
sigil-mail disconnect --provider claude
```

Other provider IDs are `openai`, `openrouter` and `grok`. Removing a saved key leaves it valid at the provider.

## Existing Sigil installations

If you have the [Sigil Read-Only 0.3.0 installer](https://www.krnali.io/sigil/jit/install/), download the [release wheel and SHA256SUMS](https://github.com/krnali-io/sigil-mail-plugins/releases/tag/v0.1.0). Set `WHEEL` to its path and `SHA256` to the published checksum.

```sh
./sigil plugins install mail --wheel "$WHEEL" --sha256 "$SHA256"
sigil-mail install-runtime
```

The second command checks the local runtime and installs it if missing. [Set up your mailbox](setup.md#1-pick-one-mailbox) before pairing the gateway.

### Paired gateway

The local dashboard starts the manager for you. To pair an existing gateway, run the manager under the same OS user as the gateway.

```sh
sigil-mail manage --account ~/.sigil-mail \
  --gateway-id YOUR_INSTALLATION --gateway-key /trusted/signing.pub.pem
```

In the gateway environment, set `SIGIL_MAIL_SOCKET` to the printed socket path and `SIGIL_MAIL_OPERATOR` to the authorised operator. Keep the directory and socket owner-only. Kubernetes deployments must explicitly share the socket.

Sigil checks the signed account, provider, permissions, expiry and plugin status on each managed read. Changing permissions, disabling the plugin or restarting the manager invalidates the session. A request already in progress may finish.

### Separate gateway

Export a signed profile. Verify the public key and installation ID independently, then check the displayed permissions before typing `APPLY`.

```sh
sigil-mail serve --policy sigil-proton.json \
  --gateway-key /trusted/signing.pub.pem --gateway-id YOUR_INSTALLATION
```

The gateway cannot revoke an exported profile remotely. It stays valid until expiry. Stop the local session with **Ctrl-C**.

Without a signed profile, `sigil-mail serve` asks you to review each read. Use `--attachments` or `--session-reads` only for standalone sessions. These flags can’t expand a signed profile.

For standalone inference, run `sigil-mail ask --config sigil-model.json` with settings such as `{"provider":"ollama","model":"qwen3.5:latest"}`.

## Verification

Run these commands from a source checkout.

```sh
uv sync --frozen --python 3.12
uv run --frozen sigil-mail install-runtime
uv run --frozen python -m unittest discover -v
uv build --wheel
```

Tests use synthetic mail, a local TLS IMAP server, simulated provider APIs and a real MCP client. Set `SIGIL_CLIENT` for independent receipt checks. Dashboard tests use `SIGIL_DASHBOARD_FIXTURES` with `gateway.pub.pem` and the headers, session, unread, gmail and outlook JSON exports for synthetic account `mail-0123456789abcdef`. Never use production exports.

# Sigil Mail

> What came in overnight and what do I need to deal with?

I wanted my AI agent to brief me on my inbox and leave unread emails unread.

Sigil Mail gives your agent **read-only access to Proton Mail, Gmail and Outlook**. You choose what it can read, from subject lines to attachments. It can’t send, move or delete mail.

[Install](#install) · [Connect your inbox](docs/setup.md) · [How it works](docs/architecture.md)

![Sigil Mail overview from krnali labs](assets/sigil-mail-terminal.png)

## Where can I use it?

Run the [v0.1.0 preview](https://github.com/krnali-io/sigil-mail-plugins/releases/tag/v0.1.0) on **macOS or Linux**.

| If you use | Connect via |
| --- | --- |
| Claude Desktop or another agent that runs local MCP tools | [`sigil-mail stdio`](docs/setup.md#local-mcp-client) |
| A local model | Ollama or a local OpenAI-compatible server |
| A hosted model | Claude, OpenAI, OpenRouter or Grok with your own API key |

**Using ChatGPT?** If your client asks for an MCP URL, you’ll need a separate authenticated HTTPS service. This plugin runs locally over stdio.

## Install

You’ll need Git, [uv](https://docs.astral.sh/uv/) and [crane](https://github.com/google/go-containerregistry/tree/main/cmd/crane).

```sh
uv tool install --python 3.12 'git+https://github.com/krnali-io/sigil-mail-plugins.git@v0.1.0'
sigil-mail install-runtime
```

This installs the plugin, Sigil Read-Only 0.3.0 and the local dashboard. You don’t need Kubernetes.

If your shell can’t find `sigil-mail`, run `uv tool update-shell`, reopen your terminal and repeat the second command.

## Connect your inbox

Start with [Proton Mail](docs/setup.md#proton-mail), [Gmail](docs/setup.md#gmail) or [Outlook](docs/setup.md#outlook). You can approve each read or allow reads for a session.

For a [daily briefing](docs/architecture.md), schedule the request in your agent. Keep the mail session running and the machine awake.

[Technical reference](docs/reference.md) · [Security](SECURITY.md) · [Apache 2.0](LICENSE)

# Sigil Mail

I want to give AI access to my email, on my terms.

**You choose the AI. Sigil enforces the permissions.**

You decide which inbox your agent can access, what it can read and when it needs your approval. Sigil checks each request and signs a receipt for every completed read.

Sigil Mail is a **read-only plugin for Proton Mail, Gmail and Outlook**. It can’t send, move or delete mail.

Connect it to your local model, your Grokbot or your [ChatGPT Dot](docs/setup.md#hosted-agents). Your call.

[Install](#install) · [Connect your inbox](docs/setup.md) · [How it works](docs/architecture.md)

![Sigil Mail overview from krnali labs](assets/sigil-mail-terminal.png)

## Where can I use it?

Run the [v0.1.0 preview](https://github.com/krnali-io/sigil-mail-plugins/releases/tag/v0.1.0) on **macOS or Linux**.

| What you use | How to connect |
| --- | --- |
| Your local model | Choose Ollama or a local OpenAI-compatible server in [Model connection](docs/setup.md#built-in-terminal-client). |
| Grokbot or another agent that can run local MCP tools | [Run `sigil-mail stdio`](docs/setup.md#local-mcp-client). |
| ChatGPT Dot or any bot that needs an MCP URL | Connect it to a [separate authenticated HTTPS endpoint](docs/setup.md#hosted-agents). |
| Grok, Claude, OpenAI or OpenRouter via API | [Connect your API key](docs/setup.md#built-in-terminal-client) in the dashboard. |

## Install

Sigil Mail requires [Sigil Read-Only 0.3.0](https://www.krnali.io/sigil/jit/install/). The second command below installs its runtime and dashboard locally. You don’t need a separate gateway or Kubernetes.

Already have the Sigil installer? [Add the Mail plugin to your existing setup](docs/reference.md#existing-sigil-installations).

For a local install, you’ll need Git, [uv](https://docs.astral.sh/uv/) and [crane](https://github.com/google/go-containerregistry/tree/main/cmd/crane).

```sh
uv tool install --python 3.12 'git+https://github.com/krnali-io/sigil-mail-plugins.git@v0.1.0'
sigil-mail install-runtime
```

If your shell can’t find `sigil-mail`, run `uv tool update-shell`, reopen your terminal and repeat the second command.

## Connect your inbox

Start with [Proton Mail](docs/setup.md#proton-mail), [Gmail](docs/setup.md#gmail) or [Outlook](docs/setup.md#outlook). You can approve each read or allow reads for a session.

For **read and unread emails**, choose **Message text** and turn off **Unread messages only**. Searches covering both go back up to seven days. [Daily briefings](docs/reference.md#read-tools) return up to ten emails at a time.

[Technical reference](docs/reference.md) · [Security](SECURITY.md) · [Apache 2.0](LICENSE)

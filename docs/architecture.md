# How Sigil Mail works

Your agent asks for mail. Sigil checks the mailbox permissions, reads only what you allow and returns the result with a signed receipt.

```mermaid
flowchart LR
  A[Your agent] <-->|MCP| S[Sigil Mail]
  S <-->|Read only| I[Your inbox]
```

**One plugin, three ways to connect.** Proton Mail uses Bridge on the same machine. Gmail uses the Gmail API. Outlook uses Microsoft Graph.

## Choose what the agent can read

| Access | What the agent can see |
| --- | --- |
| Headers only | Sender, subject and date |
| Message text | Headers and up to 6,000 characters per message |
| Text and attachments | Message text and previews of supported files up to 8 MiB |

You can limit reads to unread messages and approve each request or a whole session. For a daily briefing, allow message text and both read and unread mail.

Reading a message preserves its unread status. The plugin cannot send, move or delete messages.

## Choose a model

Use your existing MCP client, a local model or a hosted provider. Changing models leaves mailbox permissions unchanged. The built-in client asks before sharing your question and retrieved text with a hosted provider.

[Set up Sigil Mail](../README.md#quick-start) · [Technical reference](reference.md) · [Security](../SECURITY.md)

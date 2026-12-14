# How Sigil Mail works

Your agent asks for mail. Sigil checks the request against the permissions you set for that inbox. Each completed read comes with a signed receipt.

```mermaid
flowchart LR
  A[Your agent] <-->|MCP| S[Sigil Mail]
  S <-->|Read only| I[Your inbox]
```

| What do you want to do? | Choose | What your agent gets |
| --- | --- | --- |
| See what came in | Headers only | Sender, subject and date |
| Summarise emails | Message text | Headers and up to 6,000 characters per email |
| Check an invoice | Text and attachments | Message text and previews of supported files up to 8 MiB |

To cover **read and unread mail**, choose **Message text** or **Text and attachments** and turn off **Unread messages only**. Opening an email through Sigil leaves its read status unchanged.

Schedule a **daily briefing** in your agent. Keep the machine awake and the mail session running. [Search and briefing limits](reference.md#read-tools) apply.

You can approve each read or allow reads for a session. Changing models leaves those permissions intact.

[Connect your inbox](setup.md) · [Technical reference](reference.md) · [Security](../SECURITY.md)

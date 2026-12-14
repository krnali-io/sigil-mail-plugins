# Security

## Who can read your mail?

Sigil Mail limits your agent to the inbox permissions you choose. Bridge credentials and Google or Microsoft authorisations can allow broader access. Keep them private.

Use a dedicated OS account with owner-only storage. Anyone who controls it can read local data or start a separate mail session. Protect the audit records and signing keys. Keep Bridge and the Unix sockets off the network. Keep the dashboard on localhost or behind properly configured HTTPS.

## What leaves your machine?

The built-in client asks before sharing your question and retrieved text with a hosted model. Other MCP clients have their own sharing settings. Providers, chat history and downloads may retain data after a session ends.

Treat email and attachments as untrusted. Keep attachment access off unless you need it. File previews have size limits and run without an OS sandbox. Gmail may include inline content when fetching a message.

## How do I stop access?

Disable the paired plugin or press **Ctrl-C** in the terminal running `serve`. Closing the dashboard alone won’t revoke access. Requests already sent may finish. Revoke compromised keys at the provider.

Report issues privately to the maintainers. Leave out email content, credentials and signing keys.

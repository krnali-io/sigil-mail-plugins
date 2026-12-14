# Security boundary

Use a dedicated trusted OS account with owner-only storage. Anyone who controls this account can read private state or launch a standalone operator. Keep dashboard access on loopback or behind correctly configured HTTPS. Do not expose Bridge or either Unix socket. The local dashboard login changes on restart.

Bridge supplies an IMAP credential with broader capabilities than the plugin. Google and Microsoft OAuth grants allow reading mail outside the inbox. Sigil enforces the narrower scope. Tokens stay in the operator process. Protect local audit metadata and signing material. The keychain for model credentials must be unlocked. On headless systems without a supported keychain, use a one-time terminal key. Verification uses a provider metadata request, which can require permission to list models.

Read-only mail can still contain malicious instructions. Use trusted clients, limit available tools and disable attachments unless needed. Document extraction is bounded but has no OS sandbox. Gmail may return inline MIME content along with a full message. Attachments are returned to the client only when explicitly permitted. Downloads, chat history and inference providers can retain information after access ends.

The dashboard controls paired sessions. Stopping only the dashboard is not a revocation action. Disable the plugin or stop the operator. Removing a provider key does not stop requests already sent. Report problems privately to the maintainers without mailbox contents, credentials or signing material.

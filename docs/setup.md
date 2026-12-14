# Connect your first inbox

[Install Sigil Mail](../README.md#install) where you run your MCP client or the built-in terminal client. Use the same OS account in each terminal.

## 1. Pick one mailbox

Run one setup command below. It creates `~/.sigil-mail`. [Adding another account?](reference.md#multiple-mailboxes)

### Proton Mail

Open [Proton Mail Bridge](https://proton.me/mail/bridge), sign in and leave it running. Export its public certificate as `bridge.pem` in your current folder.

```sh
sigil-mail init --provider proton --cert bridge.pem
```

Enter the IMAP username from Bridge. Defaults are port 1143 and STARTTLS. If yours differ, set `--port` and `--tls` (`starttls` or `ssl`).

[Set permissions →](#2-set-permissions)

### Gmail

Enable the Gmail API and register a [desktop OAuth client](https://developers.google.com/identity/protocols/oauth2/native-app) for [gmail.readonly](https://developers.google.com/workspace/gmail/api/auth/scopes). If the app is in testing, add yourself as a test user.

```sh
sigil-mail init --provider gmail --client-id YOUR_GOOGLE_CLIENT_ID
```

Use your client ID and enter your primary email when prompted. Keep the client secret for step 3.

[Set permissions →](#2-set-permissions)

### Outlook

Register a public desktop app in Microsoft Entra with `http://localhost` as the redirect URI and delegated [Mail.Read](https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0).

```sh
sigil-mail init --provider outlook --client-id YOUR_MICROSOFT_CLIENT_ID
```

Use your application ID and enter your primary sign-in email when prompted.

## 2. Set permissions

```sh
sigil-mail dashboard --account ~/.sigil-mail
```

Open the printed URL in your browser. Sign in as `operator` with the temporary password shown there.

Under **Setup → Plugins**, enable **Sigil Mail** and select your mailbox. Start with **Headers only**, **Unread messages only** and **Review each read**. Choose an expiry and click **Save permissions**.

## 3. Start the session

Leave the dashboard running. Open a second terminal.

```sh
sigil-mail serve --managed
```

Enter the Bridge-generated IMAP password for Proton. For Gmail or Outlook, sign in through your browser. Gmail also prompts for the desktop client secret.

Wait for `Read-only INBOX connection verified`. Keep this terminal open for approvals.

## 4. Choose your client

### Local MCP client

Run `command -v sigil-mail` in another terminal. Use that path in your client’s MCP settings. For Claude Desktop, add this entry alongside any existing servers.

```json
{
  "mcpServers": {
    "sigil-mail": {
      "command": "/absolute/path/to/sigil-mail",
      "args": ["stdio"]
    }
  }
}
```

Your client chooses the model. Check its sharing settings before reading mail.

### Built-in terminal client

Under **Model connection**, choose a provider and enter a model ID that supports tool calls. For a hosted model, click **Connect API key → Test and save**.

Click **Save model**. Run `sigil-mail ask` in a third terminal. Typing `SHARE` allows the hosted provider to receive your question and retrieved text.

## 5. Try one read

Ask your agent or paste this into the terminal client.

> Show me the sender and subject of my latest unread email. Leave it unread.

In the second terminal, type `READ` within 60 seconds to approve, or press Enter to decline. Use **Ctrl-C** to stop the session. Restart it after changing permissions.

- `sigil-mail check` lists available tools without reading mail. Expect `mail_search_headers`.
- `sigil-mail history` shows recent decisions.

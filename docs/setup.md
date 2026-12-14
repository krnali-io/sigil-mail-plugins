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

Under **Setup → Plugins**, enable **Sigil Mail** and select the inbox your agent can access.

For read and unread mail, choose **Message text** and turn off **Unread messages only**. Choose **Text and attachments** if you also want file previews.

For the first test, select **Review each read**. Set an expiry and click **Save permissions**. Sigil enforces these settings whichever model you choose.

## 3. Start the session

Leave the dashboard running. Open a second terminal.

```sh
sigil-mail serve --managed
```

Enter the Bridge-generated IMAP password for Proton. For Gmail or Outlook, sign in through your browser. Gmail also prompts for the desktop client secret.

Wait for `Read-only INBOX connection verified`. Keep this terminal open for approvals.

## 4. Choose your client

### Local MCP client

Run `command -v sigil-mail` in another terminal. If your Grokbot or another agent can launch a local MCP server, use that path as the command and `stdio` as the argument. For Claude Desktop, add this entry alongside your existing servers.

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

### Hosted agents

If your ChatGPT Dot or Grokbot asks for an MCP URL, it needs an authenticated HTTPS service that can reach the mail session. This release provides local stdio only. The dashboard URL is for managing permissions. Keep it private.

Once you have a hosted service, add its MCP URL to your agent and sign in. Schedule briefings in the agent.

### Built-in terminal client

Under **Model connection**, choose Ollama or a local OpenAI-compatible server for local inference. For hosted inference, choose Grok, Claude, OpenAI or OpenRouter. Enter a model ID that supports tool calls. For a hosted model, click **Connect API key → Test and save**.

Click **Save model**. Run `sigil-mail ask` in a third terminal. Typing `SHARE` allows the hosted provider to receive your question and retrieved text.

## 5. Check your inbox

Ask your agent or paste this into the terminal client.

> Check my inbox for the last seven days. Include read and unread emails. Which ones still need a reply?

The search and each message read are separate requests. For each one, type `READ` in the second terminal within 60 seconds to approve, or press Enter to decline. Use **Ctrl-C** to stop the session. Restart it after changing permissions.

- `sigil-mail check` lists available tools without reading mail. Look for `mail_search_headers`, `mail_read_message` and `mail_daily_briefing`.
- `sigil-mail history` shows recent decisions.

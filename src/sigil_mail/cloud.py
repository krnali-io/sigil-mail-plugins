"""Delegated read-only OAuth and fixed provider endpoints. Credentials live in memory."""

import base64
import getpass
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from . import attachments
from .mime import clean, decode_part
from .common import sha, canonical

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
GRAPH = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
FIELDS = "id,subject,from,receivedDateTime,isRead,parentFolderId"
MAX = 16 * 1024 * 1024


def authorize(cfg):
    if cfg.provider == "gmail":
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request

        secret = getpass.getpass("Google desktop client secret > ")
        flow = InstalledAppFlow.from_client_config(
            {
                "installed": {
                    "client_id": cfg.client_id,
                    "client_secret": secret,
                    "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": ["http://localhost"],
                }
            },
            [SCOPE],
            autogenerate_code_verifier=True,
        )
        creds = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            timeout_seconds=180,
            authorization_prompt_message="Sign in to Google in your browser.",
            login_hint=cfg.username,
            access_type="offline",
            prompt="consent",
        )

        def token():
            if not creds.valid:
                creds.refresh(Request())
            if set(creds.granted_scopes or creds.scopes or []) != {SCOPE}:
                raise PermissionError("Unexpected scope")
            return creds.token

        return token
    import msal

    app = msal.PublicClientApplication(
        cfg.client_id, authority="https://login.microsoftonline.com/common"
    )
    scopes = ["Mail.Read"]
    result = app.acquire_token_interactive(
        scopes=scopes, login_hint=cfg.username, timeout=180
    )
    accounts = app.get_accounts(username=cfg.username)
    if (
        len(accounts) != 1
        or accounts[0]["username"].casefold() != cfg.username.casefold()
    ):
        raise PermissionError("Account mismatch")

    def token():
        nonlocal result
        result = app.acquire_token_silent(scopes, account=accounts[0]) or {}
        granted = {x.split("/")[-1].lower() for x in result.get("scope", "").split()}
        if "mail.read" not in granted or granted - {
            "mail.read",
            "openid",
            "profile",
            "email",
            "offline_access",
        }:
            raise PermissionError("Unexpected consent")
        return result["access_token"]

    return token


def segment(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9_+=/-]{1,2048}", value
    ):
        raise ValueError("Invalid provider ID")
    return quote(value, safe="")


def unpack(value):
    return base64.b64decode(
        value + "=" * (-len(value) % 4), altchars=b"-_", validate=True
    )


@dataclass(frozen=True)
class Ref:
    path: str
    fingerprint: str
    expires: float
    label: str


class Cloud:
    unread_only = False

    def __init__(self, config, token, transport=None):
        self.gmail = config.provider == "gmail"
        self.cfg = config
        self.token = token
        self.transport = transport
        self.folder = None
        self.check_access = lambda: None

    def get(self, path, params=None):
        self.check_access()
        base = GMAIL if self.gmail else GRAPH
        headers = {
            "Authorization": "Bearer " + self.token(),
            "Accept": "application/json",
        }
        if not self.gmail:
            headers["Prefer"] = 'outlook.body-content-type="text"'
        with httpx.Client(
            timeout=12,
            follow_redirects=False,
            trust_env=False,
            transport=self.transport,
        ) as client:
            with client.stream(
                "GET", base + path, params=params, headers=headers
            ) as res:
                res.raise_for_status()
                raw = bytearray()
                for b in res.iter_bytes(chunk_size=65536):
                    if len(raw) + len(b) > MAX:
                        raise ValueError("Oversized provider response")
                    raw.extend(b)
                self.check_access()
                import json

                return json.loads(raw)

    @contextmanager
    def connect(self):
        if self.gmail:
            if (
                self.get("/profile")["emailAddress"].casefold()
                != self.cfg.username.casefold()
            ):
                raise PermissionError("Wrong mailbox")
        else:
            self.folder = self.get("", {"$select": "id"})["id"]
            if not self.folder:
                raise PermissionError("Unknown inbox")
        yield self

    def header(self, row, unread):
        if self.gmail:
            labels = row["labelIds"]
            if "INBOX" not in labels:
                raise PermissionError("Outside inbox")
            headers = {
                h["name"].lower(): h["value"] for h in row["payload"].get("headers", [])
            }
            values = [headers.get(k, "") for k in ("from", "subject", "date")]
            unseen = "UNREAD" in labels
            epoch = int(row["internalDate"]) / 1000
        else:
            if not self.folder or row["parentFolderId"] != self.folder:
                raise PermissionError("Outside inbox")
            sender = (row.get("from") or {}).get("emailAddress", {})
            values = [
                sender.get("address", ""),
                row.get("subject") or "",
                row["receivedDateTime"],
            ]
            unseen = row["isRead"] is False
            epoch = datetime.fromisoformat(values[2]).timestamp()
        if unread and not unseen:
            raise PermissionError("Already read")
        item = {k: clean(v, 240) for k, v in zip(("from", "subject", "date"), values)}
        return (
            {**item, "unread": unseen},
            sha(canonical([row["id"], values, epoch])),
            epoch,
        )

    def search(self, spec, ttl):
        start = (
            int(
                datetime.fromisoformat(spec["since"])
                .replace(tzinfo=timezone.utc)
                .timestamp()
            )
            if spec["since"]
            else 0
        )
        unread = self.unread_only or spec["unread_only"]
        matches = []
        skip = spec.get("offset", 0)
        if skip > 1000:
            raise ValueError("Narrow search")
        params = (
            {"labelIds": ["INBOX", "UNREAD"] if unread else ["INBOX"], "maxResults": 50}
            if self.gmail
            else {"$select": FIELDS, "$top": 50, "$orderby": "receivedDateTime desc"}
        )
        if self.gmail and start:
            params["q"] = f"after:{start - 1}"
        if not self.gmail:
            params["$filter"] = (
                "receivedDateTime ge "
                + (spec["since"] or "1970-01-01")
                + "T00:00:00Z"
                + (" and isRead eq false" if unread else "")
            )
        for page in range(22):
            response = self.get("/messages", params)
            rows = response.get("messages", []) if self.gmail else response["value"]
            for row in rows:
                path = "/messages/" + segment(row["id"])
                if self.gmail:
                    row = self.get(
                        path,
                        {
                            "format": "metadata",
                            "metadataHeaders": ["From", "Subject", "Date"],
                        },
                    )
                try:
                    item, fp, epoch = self.header(row, unread)
                except PermissionError:
                    continue
                if epoch < start or any(
                    spec.get(k, "").casefold() not in item[field].casefold()
                    for k, field in (("subject", "subject"), ("sender", "from"))
                ):
                    continue
                if skip:
                    skip -= 1
                    continue
                if len(matches) == spec["limit"]:
                    return matches, True
                ref = Ref(
                    path,
                    fp,
                    time.monotonic() + ttl,
                    " | ".join(item[k] for k in ("date", "from", "subject")),
                )
                matches.append((item, ref))
            if self.gmail and response.get("nextPageToken"):
                params["pageToken"] = response["nextPageToken"]
            elif not self.gmail and response.get("@odata.nextLink"):
                # Never follow a server-supplied URL with a bearer token.
                from urllib.parse import urlsplit, parse_qs

                cursor = parse_qs(urlsplit(response["@odata.nextLink"]).query)["$skip"]
                if (
                    len(cursor) != 1
                    or not cursor[0].isdigit()
                    or int(cursor[0]) <= params.get("$skip", 0)
                ):
                    raise ValueError("Invalid page")
                params["$skip"] = int(cursor[0])
            else:
                return matches, False
        raise ValueError("Narrow search")

    def check_ref(self, ref, body=False):
        if time.monotonic() >= ref.expires:
            raise PermissionError("Expired handle")
        params = (
            {"format": "full" if body else "metadata"}
            if self.gmail
            else {"$select": FIELDS + (",body" if body else "")}
        )
        row = self.get(ref.path, params)
        item, fp, _ = self.header(row, self.unread_only)
        if fp != ref.fingerprint:
            raise PermissionError("Message changed")
        return item, row

    def parts(self, ref, row):
        if not self.gmail:
            listing = self.get(
                ref.path + "/attachments",
                {"$select": "id,name,contentType,size,isInline", "$top": 100},
            )
            if listing.get("@odata.nextLink"):
                raise ValueError("Too many files")
            for x in listing["value"]:
                if (
                    not x.get("isInline")
                    and x.get("@odata.type") == "#microsoft.graph.fileAttachment"
                ):
                    yield (
                        x["name"],
                        x.get("contentType") or "application/octet-stream",
                        x["size"],
                        x,
                    )
        else:

            def walk(part):
                if part.get("filename"):
                    yield (
                        part["filename"],
                        part["mimeType"],
                        part["body"]["size"],
                        part["body"],
                    )
                elif part["mimeType"].startswith("multipart/"):
                    for sub in part.get("parts", []):
                        yield from walk(sub)

            yield from walk(row["payload"])

    def read_message(self, spec, ref, include_files=False):
        self.check_ref(ref)
        item, row = self.check_ref(ref, True)
        if include_files:
            item["attachments"] = [
                dict(index=i, name=clean(name, 180), mime=clean(mime, 120), bytes=size)
                for i, (name, mime, size, _) in enumerate(self.parts(ref, row), 1)
            ]
        if self.gmail:
            part = row["payload"]
            for _ in range(12):
                if part.get("filename"):
                    return {**item, "body_unavailable": True}
                if not part["mimeType"].startswith("multipart/"):
                    break
                children = part.get("parts", [])
                if not children:
                    return {**item, "body_unavailable": True}
                part = children[0]
            if (
                part.get("filename")
                or part["mimeType"] not in ("text/plain", "text/html")
                or "data" not in part["body"]
            ):
                return {**item, "body_unavailable": True}
            if any(
                h["name"].lower() == "content-disposition"
                and "attachment" in h["value"].lower()
                for h in part.get("headers", [])
            ):
                return {**item, "body_unavailable": True}
            data = unpack(part["body"]["data"])
            html = part["mimeType"] == "text/html"
        else:
            data = row["body"]["content"].encode()
            html = row["body"]["contentType"].lower() == "html"
        return {
            **item,
            **decode_part(
                dict(
                    encoding="8BIT",
                    charset="utf-8",
                    size=len(data),
                    subtype="HTML" if html else "PLAIN",
                ),
                data,
                spec["max_chars"],
            ),
        }

    def read_attachment(self, ref, index, offset):
        _, row = self.check_ref(ref)
        if self.gmail:
            _, row = self.check_ref(ref, True)
        name, mime, size, x = list(self.parts(ref, row))[index - 1]
        if not 0 <= size <= attachments.MAX_BYTES:
            raise ValueError("File too large")
        self.check_ref(ref)
        if self.gmail:
            body = (
                x
                if "data" in x
                else self.get(ref.path + "/attachments/" + segment(x["attachmentId"]))
            )
            data = unpack(body["data"])
        else:
            obj = self.get(ref.path + "/attachments/" + segment(x["id"]))
            if (
                obj["id"] != x["id"]
                or obj["name"] != name
                or obj.get("@odata.type") != "#microsoft.graph.fileAttachment"
            ):
                raise ValueError("Changed file")
            data = unpack(obj["contentBytes"])
        return attachments.preview(
            dict(
                name=clean(name, 180),
                mime=clean(mime, 120).lower(),
                encoding="BINARY",
                size=len(data),
                charset="utf-8",
            ),
            data,
            offset,
        )

    def snapshot(self, scope, policy, register):
        rows, more = self.search({**scope, "unread_only": False}, 600)
        return {
            "messages": [
                {
                    **self.read_message({"max_chars": 6000}, ref, policy.attachments),
                    "handle": register(ref),
                }
                for _, ref in rows
            ],
            "snapshot": True,
            "more": more,
        }

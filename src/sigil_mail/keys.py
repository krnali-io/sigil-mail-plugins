"""Model credentials stay in the mail host's native credential store."""

import getpass
import re
import sys
import httpx

SERVICE = "io.krnali.sigil-mail.models"
PROVIDERS = {
    "claude": "https://api.anthropic.com/v1/models",
    "grok": "https://api.x.ai/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/key",
    "openai": "https://api.openai.com/v1/models",
}


def vault():
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    elif sys.platform == "linux":
        from keyring.backends.SecretService import Keyring
    else:
        raise RuntimeError("No supported credential store")
    return Keyring()


def headers(provider, key):
    if provider not in PROVIDERS or not re.fullmatch(r"[!-~]{8,2048}", key):
        raise ValueError("Check provider and key")
    if provider == "claude":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": "Bearer " + key}


def verify_save(provider, key, store, transport=None):
    with httpx.Client(
        timeout=12, trust_env=False, follow_redirects=False, transport=transport
    ) as client:
        response = client.get(PROVIDERS[provider], headers=headers(provider, key))
        response.raise_for_status()
        data = response.json()["data"]
        if not isinstance(data, dict if provider == "openrouter" else list):
            raise ValueError("Unexpected provider response")
    store.set_password(SERVICE, provider, key)


def manage(action, provider):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise PermissionError("Use a private terminal")
    store = vault()
    saved = bool(store.get_password(SERVICE, provider))
    if action == "status":
        print(provider, "saved locally" if saved else "no saved key")
        return
    if action == "disconnect":
        if (
            saved
            and input(
                f"Type REMOVE to delete the saved {provider} key from this device > "
            )
            == "REMOVE"
        ):
            store.delete_password(SERVICE, provider)
            print("Local key removed. Revoke the original at the provider if needed.")
        return
    if (
        saved
        and input(f"Type REPLACE to change the shared {provider} key > ") != "REPLACE"
    ):
        return
    print(
        "Verify with",
        PROVIDERS[provider],
        "and save to the system keychain. No mail will be sent.",
    )
    key = getpass.getpass(f"{provider} API key > ").strip()
    verify_save(provider, key, store)
    print(
        "Connected",
        provider,
        "on this device. Choose a tool-capable model ID in Sigil.",
    )


def resolve(provider):
    try:
        key = vault().get_password(SERVICE, provider)
    except Exception:
        key = None
    return (
        key
        or getpass.getpass(
            f"No available {provider} key. Enter a one-time API key > "
        ).strip()
    )

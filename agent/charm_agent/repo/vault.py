"""The vault: saved secrets, encrypted on disk.

Two files in the vault folder, both readable by the owner only: the key, and the entries
with each value encrypted under that key. The folder sits outside the agent's files folder,
so no file tool can reach it. The key is on the same disk, so this protects a copied or
synced entries file, not a machine someone else can already sign in to.
"""

import base64
import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit

from cryptography.fernet import Fernet

from ..config import SecretEntry, SecretKind, settings

_PUBLIC = ("id", "label", "kind", "domain", "username", "created_at")
# Every change reads the whole file and writes it back. One at a time, or a save could undo another.
_lock = threading.Lock()
# Shorter values are not hidden by vault_redact: they would blank out ordinary words.
_REDACT_MIN = 4


def _dir() -> Path:
    vault, files = settings.vault_dir.resolve(), settings.files_dir.resolve()
    if vault == files or vault.is_relative_to(files) or files.is_relative_to(vault):
        raise RuntimeError(f"the vault folder {vault} and the files folder {files} must be separate")
    vault.mkdir(parents=True, exist_ok=True)
    vault.chmod(0o700)
    return vault


def _write(path: Path, data: bytes) -> None:
    """Owner-only, and swapped in whole so a crash cannot leave half a file."""
    temp = path.with_name(path.name + ".tmp")
    with open(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as file:
        file.write(data)
    os.replace(temp, path)


def _cipher() -> Fernet:
    path = _dir() / "key"
    if not path.exists():
        _write(path, Fernet.generate_key())
    return Fernet(path.read_bytes())


def _load() -> list[dict[str, str]]:
    path = _dir() / "entries.json"
    return json.loads(path.read_text()) if path.exists() else []


def _save(rows: list[dict[str, str]]) -> None:
    _write(_dir() / "entries.json", json.dumps(rows, indent=1).encode())


def _public(row: dict[str, str]) -> SecretEntry:
    return {name: row[name] for name in _PUBLIC}  # type: ignore[return-value]


def vault_entries() -> list[SecretEntry]:
    """Every saved secret, without its value."""
    return [_public(row) for row in _load()]


def vault_put(label: str, kind: SecretKind, domain: str, username: str, value: str) -> SecretEntry:
    """Save a secret. One entry per label and domain: saving again replaces the value and keeps the id."""
    with _lock:
        rows = _load()
        old = next((row for row in rows if row["label"] == label and row["domain"] == domain), None)
        row = {
            "id": old["id"] if old else "sec_" + secrets.token_hex(6),
            "label": label,
            "kind": kind,
            "domain": domain,
            "username": username,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "secret": _cipher().encrypt(value.encode()).decode(),
        }
        _save([*(r for r in rows if r is not old), row])
    return _public(row)


def vault_value(entry_id: str) -> tuple[SecretEntry, str] | None:
    """One entry with its decrypted value. Only code that fills the value into its site may call this."""
    row = next((row for row in _load() if row["id"] == entry_id), None)
    if row is None:
        return None
    return _public(row), _cipher().decrypt(row["secret"].encode()).decode()


def vault_delete(entry_id: str) -> bool:
    with _lock:
        rows = _load()
        kept = [row for row in rows if row["id"] != entry_id]
        if len(kept) == len(rows):
            return False
        _save(kept)
    return True


def vault_redact(text: str) -> str:
    """The text with every saved value blanked out, also where it is URL-encoded or base64-encoded.

    The last line of defence: whatever a tool hands back, a saved value does not reach the model.
    It cannot see into pictures, so a tool must never return a screenshot of a filled-in field.
    """
    rows = _load()
    if not rows:
        return text
    cipher = _cipher()
    for row in rows:
        value = cipher.decrypt(row["secret"].encode()).decode()
        if len(value) < _REDACT_MIN:
            continue
        hidden = f"[vault secret: {row['label']}]"
        for shape in {value, quote(value, safe=""), quote_plus(value), base64.b64encode(value.encode()).decode()}:
            text = text.replace(shape, hidden)
    return text


# --- which pages an entry may be filled on ---

# Second-level labels under a country code that are not a site of their own: example.co.uk, uni.edu.au.
_COUNTRY_SECOND = {"co", "com", "ac", "edu", "gov", "org", "net", "ne", "or", "go", "gob", "nic", "ltd", "plc", "sch"}
# Hosts where anyone can get a subdomain. Each subdomain there is a different owner, so it is a site of its own.
_SHARED_HOSTS = {
    "github.io", "github.dev", "vercel.app", "netlify.app", "herokuapp.com", "pages.dev", "workers.dev", "web.app",
    "firebaseapp.com", "appspot.com", "azurewebsites.net", "cloudfront.net", "amazonaws.com", "blogspot.com",
    "wordpress.com", "glitch.me", "onrender.com", "fly.dev", "ngrok.io", "ngrok-free.app", "ngrok.app", "repl.co",
    "replit.dev", "myshopify.com", "wixsite.com", "squarespace.com", "notion.site", "substack.com", "carrd.co",
    "webflow.io", "framer.app", "surge.sh", "deno.dev", "railway.app", "up.railway.app", "streamlit.app",
}
# Sign-in services that sign people in for many organisations. A password saved for an organisation may be filled
# here when its username is an email at that organisation, since that is the account the service signs in.
_SIGN_IN_SERVICES = re.compile(
    r"(?:^|\.)(?:login\.microsoftonline\.com|login\.microsoft\.com|login\.live\.com|accounts\.google\.com"
    r"|okta\.com|oktapreview\.com|onelogin\.com|auth0\.com|pingone\.com|pingidentity\.com|jumpcloud\.com)$"
)


def site_host(address: str) -> str:
    """The host of a web address or bare domain, lower case. Empty if there is none."""
    text = address.strip().lower()
    host = urlsplit(text if "//" in text else f"//{text}").hostname or ""
    return host.rstrip(".")


def site_family(host: str) -> str:
    """The site a host belongs to: shibboleth.nyu.edu -> nyu.edu, www.bbc.co.uk -> bbc.co.uk. A subdomain of a
    shared host is its own site: alice.github.io stays alice.github.io."""
    labels = host.split(".")
    for size in (3, 2):
        if len(labels) > size and ".".join(labels[-size:]) in _SHARED_HOSTS:
            return ".".join(labels[-size - 1 :])
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _COUNTRY_SECOND:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def fits_site(entry: SecretEntry, address: str) -> bool:
    """Whether an entry may be filled on the page at this address: anywhere on the site it was saved for, or on a
    sign-in service when its username is an email at that site."""
    host = site_host(address)
    if not host or not entry["domain"]:
        return False
    family = site_family(entry["domain"])
    if site_family(host) == family:
        return True
    email_site = entry["username"].rpartition("@")[2].lower() if "@" in entry["username"] else ""
    return bool(_SIGN_IN_SERVICES.search(host)) and bool(email_site) and site_family(email_site) == family

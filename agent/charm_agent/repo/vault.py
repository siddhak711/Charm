"""The vault: saved secrets, encrypted on disk.

Two files in the vault folder, both readable by the owner only: the key, and the entries
with each value encrypted under that key. The folder sits outside the agent's files folder,
so no file tool can reach it. The key is on the same disk, so this protects a copied or
synced entries file, not a machine someone else can already sign in to.
"""

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet

from ..config import SecretEntry, SecretKind, settings

_PUBLIC = ("id", "label", "kind", "domain", "username", "created_at")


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
    rows = _load()
    kept = [row for row in rows if row["id"] != entry_id]
    if len(kept) == len(rows):
        return False
    _save(kept)
    return True

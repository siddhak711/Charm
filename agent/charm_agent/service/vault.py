"""The vault's rules: what may be saved, and the one site each secret may be used on."""

from typing import get_args
from urllib.parse import urlsplit

from ..providers import SecretEntry, SecretKind, vault_entries, vault_put, vault_value

SECRET_TOOL = "request_secret"
KINDS: tuple[str, ...] = get_args(SecretKind)
NO_CARDS = "Charm does not store card numbers. Pay with a one-time card or a payment service instead."


class VaultError(ValueError):
    """A request the vault refuses. The message is safe to show to the user and to the model."""


def site_of(address: str) -> str:
    """The host of a web address or bare domain, lower case. Empty if there is none."""
    text = address.strip().lower()
    host = urlsplit(text if "//" in text else f"//{text}").hostname or ""
    return host.rstrip(".")


def _is_card_number(value: str) -> bool:
    digits = value.replace(" ", "").replace("-", "")
    if not digits.isdigit() or not 13 <= len(digits) <= 19:
        return False
    # Luhn checksum: every real card number passes it.
    total = 0
    for place, digit in enumerate(int(d) for d in reversed(digits)):
        doubled = digit * 2 if place % 2 else digit
        total += doubled - 9 if doubled > 9 else doubled
    return total % 10 == 0


def check_request(label: str, kind: str, domain: str) -> tuple[str, SecretKind, str]:
    """Clean up what the agent asked for, or refuse it."""
    label, site = label.strip(), site_of(domain)
    if not label or len(label) > 100:
        raise VaultError("The label must be 1 to 100 characters.")
    if kind not in KINDS:
        raise VaultError(f"The kind must be one of: {', '.join(KINDS)}. {NO_CARDS}")
    if "." not in site:
        raise VaultError(f"{domain!r} is not a website. Give the site the secret is for, like accounts.example.com.")
    return label, kind, site  # type: ignore[return-value]


def save_secret(label: str, kind: str, domain: str, username: str, value: str) -> SecretEntry:
    label, kind, site = check_request(label, kind, domain)
    if _is_card_number(value):
        raise VaultError(NO_CARDS)
    return vault_put(label, kind, site, username.strip(), value)


def find_secret(label: str, domain: str) -> SecretEntry | None:
    label, site = label.strip(), site_of(domain)
    return next((e for e in vault_entries() if e["label"] == label and e["domain"] == site), None)


def fill_value(entry_id: str, field: str, address: str) -> str:
    """What the browser types into a sign-in box: the password, or the saved username. For its own site only."""
    entry, value = secret_for_site(entry_id, address)
    if field == "password":
        return value
    if not entry["username"]:
        raise VaultError(f"{entry['label']} has no username saved. Type the username with browser_type.")
    return entry["username"]


def secret_for_site(entry_id: str, address: str) -> tuple[SecretEntry, str]:
    """The value of one entry, released only for the exact site it was saved for.

    This is the only way a value leaves the vault. The caller must type it straight into the
    page at `address` and must never put it in a tool result, a log, or anything the model reads.
    """
    found = vault_value(entry_id)
    if found is None:
        raise VaultError(f"There is no vault entry {entry_id}.")
    entry, value = found
    if site_of(address) != entry["domain"]:
        raise VaultError(f"{entry['label']} is saved for {entry['domain']} only. It cannot be used on {site_of(address) or address!r}.")
    return entry, value

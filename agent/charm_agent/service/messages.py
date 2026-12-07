"""The user's iMessage and SMS history, read from the Mac's Messages database. Read only: the database is
opened in read-only mode and nothing here sends, changes or deletes a message, so no tool needs approval.

macOS guards the database. The process running the agent (Terminal, or the background service) needs
Full Disk Access, in System Settings, Privacy & Security. Without it the tools are not loaded.
"""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

MESSAGES_DB = Path.home() / "Library" / "Messages" / "chat.db"
CONTACTS_DIR = Path.home() / "Library" / "Application Support" / "AddressBook"

_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)  # Apple's reference date.
_MAX = 200
# Each row is one message with its chat. Tapbacks ("Loved ...") are associated messages and left out.
_ROWS = """
    SELECT c.ROWID, m.date, m.is_from_me, h.id, m.text, m.attributedBody, m.cache_has_attachments
    FROM message m
    JOIN chat_message_join j ON j.message_id = m.ROWID
    JOIN chat c ON c.ROWID = j.chat_id
    LEFT JOIN handle h ON h.ROWID = m.handle_id
    WHERE COALESCE(m.associated_message_type, 0) = 0 {where}
    ORDER BY m.date DESC
"""


def _open(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def messages_available() -> bool:
    """True when the Messages database exists and this process may read it."""
    try:
        with closing(_open(MESSAGES_DB)) as db:
            db.execute("SELECT 1 FROM message LIMIT 1").fetchall()
    except sqlite3.Error:
        return False
    return True


def body_text(blob: bytes | None) -> str:
    """The text inside an attributedBody: an NSAttributedString in Apple's typedstream format. Newer
    macOS leaves message.text empty and keeps the text only here. The string follows the NSString class
    name and a fixed 5-byte header, prefixed by its length: one byte, or 0x81 then 2 bytes, or 0x82 then 4."""
    if not blob:
        return ""
    start = blob.find(b"NSString")
    if start < 0:
        return ""
    i = start + len(b"NSString") + 5
    if i >= len(blob):
        return ""
    size, i = blob[i], i + 1
    if size == 0x81:
        size, i = int.from_bytes(blob[i : i + 2], "little"), i + 2
    elif size == 0x82:
        size, i = int.from_bytes(blob[i : i + 4], "little"), i + 4
    return blob[i : i + size].decode("utf-8", "replace")


def _when(date: int) -> datetime:
    # Nanoseconds since 2001 on any macOS from the last decade; seconds on very old databases.
    seconds = date / 1e9 if date > 1e11 else date
    return (_EPOCH + timedelta(seconds=seconds)).astimezone()


def _phone_key(number: str) -> str:
    """The last 10 digits, so +1 (555) 123-4567 and 5551234567 match."""
    return re.sub(r"\D", "", number)[-10:]


def _contacts() -> dict[str, str]:
    """Phone keys and lowercased emails to contact names, from every local Contacts database.
    Empty when Contacts cannot be read: handles then show as numbers and addresses."""
    names: dict[str, str] = {}
    for path in [*CONTACTS_DIR.glob("Sources/*/AddressBook-v22.abcddb"), CONTACTS_DIR / "AddressBook-v22.abcddb"]:
        try:
            with closing(_open(path)) as db:
                people = {
                    pk: " ".join(p for p in (first, last) if p) or org or ""
                    for pk, first, last, org in db.execute("SELECT Z_PK, ZFIRSTNAME, ZLASTNAME, ZORGANIZATION FROM ZABCDRECORD")
                }
                for owner, number in db.execute("SELECT ZOWNER, ZFULLNUMBER FROM ZABCDPHONENUMBER"):
                    if number and people.get(owner) and _phone_key(number):
                        names.setdefault(_phone_key(number), people[owner])
                for owner, address in db.execute("SELECT ZOWNER, ZADDRESS FROM ZABCDEMAILADDRESS"):
                    if address and people.get(owner):
                        names.setdefault(address.lower(), people[owner])
        except sqlite3.Error:
            continue
    return names


class _Reader:
    """One open, read-only view of the database, with handles resolved to contact names."""

    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db
        self.contacts = _contacts()
        self.members: dict[int, list[str]] = {}
        for chat, handle in db.execute("SELECT chat_id, h.id FROM chat_handle_join JOIN handle h ON h.ROWID = handle_id"):
            self.members.setdefault(chat, []).append(handle)
        self.titles = dict(db.execute("SELECT ROWID, COALESCE(display_name, '') FROM chat"))

    def name(self, handle: str | None) -> str:
        if not handle:
            return "Someone"
        found = self.contacts.get(handle.lower()) or ("@" not in handle and self.contacts.get(_phone_key(handle)))
        return f"{found} ({handle})" if found else handle

    def chat_label(self, chat: int) -> str:
        people = ", ".join(self.name(h) for h in self.members.get(chat, []))
        title = self.titles.get(chat, "")
        return f"{title} [{people}]" if title and people else title or people or "Unknown chat"

    def involves(self, chat: int, person: str) -> bool:
        """Whether the chat's name, a member's contact name, address or phone number contains person."""
        needle, phone = person.strip().lower(), _phone_key(person)
        if not needle or needle in self.chat_label(chat).lower():
            return True
        return len(phone) >= 7 and any(phone in _phone_key(h) for h in self.members.get(chat, []) if "@" not in h)

    def rows(self, where: str = "", args: tuple = ()) -> Iterator[tuple[int, datetime, str, str]]:
        """Messages newest first, as (chat, when, sender, text)."""
        for chat, date, mine, handle, text, body, attached in self.db.execute(_ROWS.format(where=where), args):
            # One line per message: line breaks inside a message become " / ". U+FFFC marks an attachment.
            words = re.sub(r"\s*\n\s*", " / ", (text or body_text(body)).replace("\ufffc", "").strip())
            if attached:
                words = f"{words} [attachment]".strip()
            if words:
                yield chat, _when(date), "Me" if mine else self.name(handle), words


def _reading() -> closing[sqlite3.Connection]:
    return closing(_open(MESSAGES_DB))


def _limit(n: int) -> int:
    return max(1, min(int(n), _MAX))


def _line(when: datetime, sender: str, text: str) -> str:
    return f"{when:%Y-%m-%d %H:%M} {sender}: {text}"


def _unreadable(error: sqlite3.Error) -> str:
    return (
        f"Error: could not read Messages ({error}). Tell the user to give the app running Charm Full Disk"
        " Access in System Settings, Privacy & Security, then restart Charm."
    )


def messages_chats(person: str = "", limit: int = 20) -> str:
    """List the user's iMessage and SMS conversations, most recent first: chat id, who is in it, when the
    last message came, and what it said. person narrows to chats whose name, contact name, phone number or
    email contains it. Use the chat id with messages_read."""
    try:
        with _reading() as db:
            reader, seen, out = _Reader(db), set(), []
            for chat, when, sender, text in reader.rows():
                if chat in seen:
                    continue
                seen.add(chat)
                if not reader.involves(chat, person):
                    continue
                out.append(f"chat {chat}: {reader.chat_label(chat)}. Last {_line(when, sender, text[:160])}")
                if len(out) >= _limit(limit):
                    break
    except sqlite3.Error as error:
        return _unreadable(error)
    if not out:
        return f"No conversations match {person!r}." if person.strip() else "No conversations."
    return "\n".join(out)


def messages_read(chat_id: int, limit: int = 50, before: str = "") -> str:
    """Read one conversation, oldest to newest: the last `limit` messages, or the last ones before
    `before` (a date or date and time, like 2026-11-30 or 2026-11-30T18:00). Get chat_id from
    messages_chats or messages_search."""
    try:
        until = datetime.fromisoformat(before).astimezone() if before else None
    except ValueError:
        return f"Error: {before!r} is not a date. Use a form like 2026-11-30 or 2026-11-30T18:00."
    where, args = "AND c.ROWID = ?", (int(chat_id),)
    if until:
        where, args = where + " AND m.date < ?", (*args, int((until - _EPOCH).total_seconds() * 1e9))
    try:
        with _reading() as db:
            reader = _Reader(db)
            rows = [r for _, r in zip(range(_limit(limit)), reader.rows(where, args))]
            label = reader.chat_label(int(chat_id))
    except sqlite3.Error as error:
        return _unreadable(error)
    if not rows:
        return f"No messages in chat {chat_id}" + (f" before {before}." if before else ".")
    lines = [_line(when, sender, text) for _, when, sender, text in reversed(rows)]
    return f"chat {chat_id}: {label}\n" + "\n".join(lines)


def messages_search(query: str, person: str = "", limit: int = 30) -> str:
    """Search the text of the user's iMessages and SMS, newest first, ignoring case. person narrows to
    conversations whose name, contact name, phone number or email contains it. Each hit names its chat id,
    so messages_read can show what was said around it."""
    needle = query.strip().lower()
    if not needle:
        return "Error: give words to search for."
    out = []
    try:
        with _reading() as db:
            reader = _Reader(db)
            for chat, when, sender, text in reader.rows():
                if needle in text.lower() and reader.involves(chat, person):
                    out.append(f"chat {chat} ({reader.chat_label(chat)}) {_line(when, sender, text)}")
                if len(out) >= _limit(limit):
                    break
    except sqlite3.Error as error:
        return _unreadable(error)
    return "\n".join(out) if out else f"No messages contain {query!r}."


_CODE_WORDS = re.compile(r"code|passcode|pin|verif|one[- ]time|otp|mfa|2fa|sign[- ]?in|log[- ]?in", re.IGNORECASE)
_CODE = re.compile(r"(?<![\d.,:/$-])\d{4,8}(?![\d.,:/%-]\d)")
_CODE_MINUTES = 15  # The longest any sign-in code lasts. Older ones have expired.


def sign_in_codes(rows: Iterator[tuple[int, datetime, str, str]], now: datetime, minutes: int) -> list[str]:
    """Sign-in codes texted within the last `minutes`, newest first, each with when it came and its age."""
    since = now - timedelta(minutes=minutes)
    found = []
    for _, when, sender, text in rows:
        if when < since:
            break  # Rows come newest first: everything after this is older still.
        codes = _CODE.findall(text) if sender != "Me" and _CODE_WORDS.search(text) else []
        if codes:
            age = max(0, int((now - when).total_seconds() // 60))
            found.append(f"{', '.join(codes)} from {sender} at {when:%H:%M} ({age} min ago): {text[:160]}")
    return found


def messages_codes(minutes: int = 5) -> str:
    """Sign-in codes (Duo, verification, one-time passcodes) texted to the user in the last `minutes`
    (at most 15), newest first, each with the time it came. Call it right after the site sends a code and
    type the newest one. Older codes have expired and are never listed."""
    minutes = max(1, min(int(minutes), _CODE_MINUTES))
    now = datetime.now().astimezone()
    try:
        with _reading() as db:
            found = sign_in_codes(_Reader(db).rows(), now, minutes)
    except sqlite3.Error as error:
        return _unreadable(error)
    if not found:
        return f"No sign-in code has come in the last {minutes} minutes ({now:%H:%M} now). Wait a little and call again."
    return f"Now {now:%H:%M}. Newest first:\n" + "\n".join(found)


MESSAGES_TOOLS = [messages_chats, messages_read, messages_search, messages_codes]

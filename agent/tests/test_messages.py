"""Offline tests for the Messages connector, over a small Messages database and Contacts database built
here with the same tables macOS uses.

Run: python3 -m unittest discover -s tests -t .
"""

import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent import runtime, service
    from tests.fakes import fake_model
    from charm_agent.service import messages
    from langchain_core.tools import StructuredTool
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


def typedstream(text: str) -> bytes:
    """An attributedBody as macOS writes it: header, class chain, then the NSString with its length."""
    data = text.encode()
    size = bytes([len(data)]) if len(data) < 0x80 else b"\x81" + len(data).to_bytes(2, "little")
    return (
        b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00\x84\x84\x08NSObject\x00\x85"
        b"\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+" + size + data + b"\x86\x84\x02iI\x01\x05\x92\x84\x84\x84"
    )


def apple_ns(when: datetime) -> int:
    return int((when - datetime(2001, 1, 1, tzinfo=timezone.utc)).total_seconds() * 1e9)


def build_messages(path: Path) -> None:
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
        CREATE TABLE chat (ROWID INTEGER PRIMARY KEY, chat_identifier TEXT, display_name TEXT);
        CREATE TABLE chat_handle_join (chat_id INTEGER, handle_id INTEGER);
        CREATE TABLE chat_message_join (chat_id INTEGER, message_id INTEGER);
        CREATE TABLE message (ROWID INTEGER PRIMARY KEY, text TEXT, attributedBody BLOB, date INTEGER,
            is_from_me INTEGER, handle_id INTEGER, associated_message_type INTEGER, cache_has_attachments INTEGER);
        INSERT INTO handle VALUES (1, '+15551234567'), (2, 'sam@example.com'), (3, '+15559990000');
        INSERT INTO chat VALUES (1, '+15551234567', ''), (2, 'chat99', 'Climbing crew');
        INSERT INTO chat_handle_join VALUES (1, 1), (2, 2), (2, 3);
        """
    )
    day = lambda h: apple_ns(datetime(2026, 12, 1, h, tzinfo=timezone.utc))  # noqa: E731
    rows = [
        (1, "Dinner\nat 7?", None, day(10), 0, 1, 0, 0, 1),
        (2, None, typedstream("Yes, see you there"), day(11), 1, 0, 0, 0, 1),
        (3, "Loved “Yes, see you there”", None, day(12), 0, 1, 2000, 0, 1),  # A tapback.
        (4, None, typedstream("Gym tomorrow? " + "x" * 200), day(13), 0, 2, 0, 0, 2),
        (5, "\ufffc", None, day(14), 0, 3, 0, 1, 2),  # A photo alone.
    ]
    for rowid, text, body, date, mine, handle, kind, attached, chat in rows:
        db.execute("INSERT INTO message VALUES (?,?,?,?,?,?,?,?)", (rowid, text, body, date, mine, handle, kind, attached))
        db.execute("INSERT INTO chat_message_join VALUES (?, ?)", (chat, rowid))
    db.commit()
    db.close()


def build_contacts(folder: Path) -> None:
    source = folder / "Sources" / "ABC"
    source.mkdir(parents=True)
    db = sqlite3.connect(source / "AddressBook-v22.abcddb")
    db.executescript(
        """
        CREATE TABLE ZABCDRECORD (Z_PK INTEGER PRIMARY KEY, ZFIRSTNAME TEXT, ZLASTNAME TEXT, ZORGANIZATION TEXT);
        CREATE TABLE ZABCDPHONENUMBER (ZOWNER INTEGER, ZFULLNUMBER TEXT);
        CREATE TABLE ZABCDEMAILADDRESS (ZOWNER INTEGER, ZADDRESS TEXT);
        INSERT INTO ZABCDRECORD VALUES (1, 'Maya', 'Patel', NULL), (2, 'Sam', NULL, NULL);
        INSERT INTO ZABCDPHONENUMBER VALUES (1, '(555) 123-4567');
        INSERT INTO ZABCDEMAILADDRESS VALUES (2, 'Sam@Example.com');
        """
    )
    db.commit()
    db.close()


class MessagesConnector(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        build_messages(folder / "chat.db")
        build_contacts(folder / "AddressBook")
        self.enterContext(mock.patch.object(messages, "MESSAGES_DB", folder / "chat.db"))
        self.enterContext(mock.patch.object(messages, "CONTACTS_DIR", folder / "AddressBook"))

    def test_lists_chats_newest_first_with_contact_names(self):
        listing = messages.messages_chats().splitlines()
        self.assertEqual(len(listing), 2)
        self.assertTrue(listing[0].startswith("chat 2: Climbing crew [Sam (sam@example.com), +15559990000]"))
        self.assertIn("[attachment]", listing[0])
        self.assertTrue(listing[1].startswith("chat 1: Maya Patel (+15551234567)"))

    def test_finds_a_chat_by_name_or_number(self):
        self.assertTrue(messages.messages_chats(person="maya").startswith("chat 1:"))
        self.assertTrue(messages.messages_chats(person="555-123-4567").startswith("chat 1:"))
        self.assertIn("No conversations match", messages.messages_chats(person="nobody"))

    def test_reads_a_chat_oldest_first_without_tapbacks(self):
        lines = messages.messages_read(1).splitlines()
        self.assertEqual(lines[0], "chat 1: Maya Patel (+15551234567)")
        self.assertTrue(lines[1].endswith("Maya Patel (+15551234567): Dinner / at 7?"))
        self.assertTrue(lines[2].endswith("Me: Yes, see you there"))
        self.assertEqual(len(lines), 3)

    def test_reads_before_a_date(self):
        self.assertEqual(len(messages.messages_read(1, before="2026-12-01T10:30:00+00:00").splitlines()), 2)
        self.assertIn("not a date", messages.messages_read(1, before="soon"))

    def test_searches_text_kept_only_in_attributed_body(self):
        hits = messages.messages_search("GYM").splitlines()
        self.assertEqual(len(hits), 1)
        self.assertIn("chat 2 (Climbing crew", hits[0])
        self.assertIn("x" * 200, hits[0])  # A long body uses the two-byte length.
        self.assertIn("No messages contain", messages.messages_search("gym", person="maya"))

    def test_unreadable_database_explains_full_disk_access(self):
        with mock.patch.object(messages, "MESSAGES_DB", Path("/nonexistent/chat.db")):
            self.assertFalse(messages.messages_available())
            self.assertIn("Full Disk Access", messages.messages_chats())
        self.assertTrue(messages.messages_available())

    def test_never_writes(self):
        with self.assertRaises(sqlite3.OperationalError):
            with messages._reading() as db:
                db.execute("DELETE FROM message")


class Wiring(unittest.TestCase):
    def test_the_agent_gets_the_tools_with_no_approval_and_replays_never_read_real_messages(self):
        built, replayed = [], []
        with (
            mock.patch.object(messages, "MESSAGES_DB", Path("/nonexistent/chat.db")),
            mock.patch.object(runtime, "messages_available", lambda: True),
            mock.patch.object(runtime, "build_agent", lambda tools=(): built.append(list(tools)) or object()),
            mock.patch.multiple(
                runtime, **{f"{name}_available": (lambda: False) for name in ("gmail", "drive", "calendar", "granola", "linkedin", "browser")}
            ),
        ):
            try:
                asyncio.run(runtime.startup(replay=lambda name, arguments: replayed.append(name) or "from the replay"))
                self.assertEqual(sorted(tool.name for tool in built[-1]), ["messages_chats", "messages_codes", "messages_read", "messages_search"])
                self.assertTrue(runtime.connections()["messages"]["connected"])
                said = {tool.name: tool for tool in built[-1]}["messages_search"].invoke({"query": "dinner"})
                self.assertEqual((said, replayed), ("from the replay", ["messages_search"]))
            finally:
                asyncio.run(runtime.shutdown())
        self.assertFalse(runtime.connections()["messages"]["connected"])

    def test_the_prompt_names_them_and_none_pause_for_approval(self):
        tools = [StructuredTool.from_function(read) for read in messages.MESSAGES_TOOLS]
        with (
            mock.patch.object(service, "create_deep_agent") as create,
            mock.patch.object(service, "build_model", return_value=fake_model()),
            mock.patch.object(service, "gmail_available", return_value=False),
        ):
            service.build_agent(tools)
        kwargs = create.call_args.kwargs
        self.assertIn("iMessage and SMS", kwargs["system_prompt"])
        self.assertFalse(set(kwargs["interrupt_on"]) & {tool.name for tool in tools})


class AttributedBody(unittest.TestCase):
    def test_decodes_what_macos_writes(self):
        try:
            import Foundation
        except ImportError:
            self.skipTest("needs macOS Foundation (PyObjC) to write a real attributedBody")
        for text in ["Hello", "x" * 300, "héllo 👋"]:
            body = Foundation.NSAttributedString.alloc().initWithString_(text)
            self.assertEqual(messages.body_text(bytes(Foundation.NSArchiver.archivedDataWithRootObject_(body))), text)

    def test_empty_and_unrecognised_bodies(self):
        self.assertEqual(messages.body_text(None), "")
        self.assertEqual(messages.body_text(b"not a typedstream"), "")


if __name__ == "__main__":
    unittest.main()

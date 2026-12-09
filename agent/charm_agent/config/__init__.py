"""Layer 2: config. Settings read from the environment. Imports: types."""

import os
from pathlib import Path

from dotenv import load_dotenv

from ..types import ChatRequest, Decision, Event, IssueReport, Preferences, ResumeRequest, SecretEntry, SecretFill, SecretKind, SecretNew, SessionRecord, Settings, MAIN_THREAD, Answer, Say, FeedEvent, Waiting, Note, NoteEvent, Triage, Verdict

# The key lives in the repo-root .env.local, shared with the web app.
_ROOT = Path(__file__).resolve().parents[3]
load_dotenv(_ROOT / ".env.local")
load_dotenv(_ROOT / ".env")

DEFAULT_PROMPT = (
    "You are Charm, a personal assistant. You can search the web and read, write, "
    "and search files in the user's Charm folder. Use your tools when they help. "
    "Keep replies short unless asked for detail."
)


# How the one long conversation is kept short, in tokens as the agent counts them. Haiku 5.5 on
# OpenRouter costs five times as much once a request passes 100k tokens, and models find things worse
# in a very long history, so the hard limit sits well below that. These are starting points: tune them
# on real conversations.
COMPACT_TRIGGER_TOKENS = 80_000  # Older history is condensed once a model call reaches this, prompt and tools included.
COMPACT_KEEP_TOKENS = 20_000  # The newest stretch kept word for word when it is condensed.
TRUNCATE_ARGS_TOKENS = 40_000  # From here, long arguments of old tool calls (a whole file written) are shortened.


# The agent's own model may also be DeepSeek V4.1 Flash, which costs a fraction of Haiku.
CHEAP_AGENT_MODELS = ("deepseek/deepseek-v4.1-flash",)


def cheap_agent_model(name: str) -> str:
    """The agent's model: Haiku, or one of the cheap models above. Anything else stops the program."""
    if any(model in name.lower() for model in CHEAP_AGENT_MODELS):
        return name
    return haiku_only(name)


def haiku_only(name: str) -> str:
    """This project runs on Claude Haiku alone: Sonnet and Opus cost 20 to 40 times as much, and
    a setting that names one stops the program instead of quietly spending."""
    if "haiku" not in name.lower():
        raise RuntimeError(f"{name!r} is not a Haiku model. This project uses Claude Haiku only.")
    return name


def _harness(root: Path) -> tuple[str, str]:
    """(version, prompt overlay) of the harness the agent runs. CHARM_HARNESS_VERSION picks one
    (replays use this to test a candidate); otherwise the version named in <root>/active, which
    promote and rollback move. No active file: no harness set up, the built-in prompt alone.

    The layout is shared with charm_evals, which writes it: versions/<version>/prompt.md is
    text added after the base prompt."""
    version = os.environ.get("CHARM_HARNESS_VERSION", "")
    if not version:
        # The self-improvement loop is off unless switched on: the agent runs its built-in
        # harness and ignores any promoted version. Replays still pin a version explicitly.
        if os.environ.get("CHARM_SELF_IMPROVE", "") not in ("1", "true", "on"):
            return "", ""
        try:
            version = (root / "active").read_text().strip()
        except FileNotFoundError:
            return "", ""
    folder = root / "versions" / version
    if not version or "/" in version or not folder.is_dir():
        # Running some other harness than the one asked for would hide the problem. Stop instead.
        raise RuntimeError(f"harness version {version!r} not found in {root / 'versions'}")
    overlay = folder / "prompt.md"
    return version, overlay.read_text().strip() if overlay.is_file() else ""


_HARNESS_DIR = Path(os.environ.get("CHARM_HARNESS_DIR", "~/.charm/harness")).expanduser()


def current_harness() -> tuple[str, str]:
    """(version, prompt overlay) of the harness to run now, read fresh on every call: promote and
    rollback move the active version while the agent runs, and the agent rebuilds on it."""
    return _harness(_HARNESS_DIR)


current_harness()  # A harness that names a missing version stops the agent at start, not mid-chat.
_BASE_PROMPT = os.environ.get("CHARM_AGENT_SYSTEM_PROMPT", DEFAULT_PROMPT)

# The agent works on DeepSeek V4.1 Flash through OpenRouter. Grading, review (charm_evals, charm_improve),
# the gatekeeper and web search stay on Claude Haiku 5.5.
_MODEL = cheap_agent_model(os.environ.get("CHARM_AGENT_MODEL", "openrouter:deepseek/deepseek-v4.1-flash"))
# Each model service reads its own key: openrouter:<vendor>/<model> needs OpenRouter's, everything else Anthropic's.
_KEY_NAME = "OPENROUTER_API_KEY" if _MODEL.startswith("openrouter:") else "ANTHROPIC_API_KEY"

settings = Settings(
    model=_MODEL,
    base_prompt=_BASE_PROMPT,
    files_dir=Path(os.environ.get("CHARM_AGENT_FILES_DIR", "~/Charm Files")).expanduser(),
    host=os.environ.get("CHARM_AGENT_HOST", "127.0.0.1"),
    port=int(os.environ.get("CHARM_AGENT_PORT", "8123")),
    has_api_key=bool(os.environ.get(_KEY_NAME)),
    api_key_name=_KEY_NAME,
    openrouter_api_key=os.environ.get("OPENROUTER_API_KEY", ""),
    search_model=haiku_only(os.environ.get("CHARM_AGENT_SEARCH_MODEL", "anthropic/claude-haiku-5.5")),
    browser_profile=Path(os.environ.get("CHARM_AGENT_BROWSER_PROFILE", "~/.charm/browser-profile")).expanduser(),
    browser=os.environ.get("CHARM_AGENT_BROWSER", ""),
    browser_visible=os.environ.get("CHARM_AGENT_BROWSER_VISIBLE", "") not in ("", "0", "false"),
    # One Composio connected account per user id. A fixed value until there is sign-in.
    user_id=os.environ.get("CHARM_USER_ID", "default"),
    # Saved secrets. Kept outside the files folder so the agent's file tools cannot reach them.
    vault_dir=Path(os.environ.get("CHARM_VAULT_DIR", "~/.charm/vault")).expanduser(),
    composio_api_key=os.environ.get("COMPOSIO_API_KEY", ""),
    # Live conversations, one JSONL file each, read by charm_improve. Set to "" to turn logging off.
    traces_dir=Path(_traces).expanduser() if (_traces := os.environ.get("CHARM_TRACES_DIR", "~/.charm/traces")) else None,
    harness_dir=_HARNESS_DIR,
    memory_dir=Path(os.environ.get("CHARM_MEMORY_DIR", "~/.charm/memory")).expanduser(),
    preferences_file=Path(os.environ.get("CHARM_PREFERENCES_FILE", "~/.charm/preferences.json")).expanduser(),
    state_db=Path(os.environ.get("CHARM_STATE_DB", "~/.charm/state.db")).expanduser(),
    archive_dir=Path(os.environ.get("CHARM_ARCHIVE_DIR", "~/.charm/archive")).expanduser(),
    feed_file=Path(os.environ.get("CHARM_FEED_FILE", "~/.charm/feed.jsonl")).expanduser(),
    inbox_db=Path(os.environ.get("CHARM_INBOX_DB", "~/.charm/inbox.db")).expanduser(),
    gate_model=haiku_only(os.environ.get("CHARM_GATE_MODEL", "anthropic/claude-haiku-5.5")),
    watch=os.environ.get("CHARM_WATCH", "") not in ("", "0", "false", "off"),
    brightspace_calendar=os.environ.get("CHARM_BRIGHTSPACE_CALENDAR", "").strip(),
)

__all__ = [
    "MAIN_THREAD",
    "Answer",
    "Say",
    "FeedEvent",
    "Waiting",
    "Note",
    "NoteEvent",
    "Triage",
    "Verdict",
    "COMPACT_KEEP_TOKENS",
    "COMPACT_TRIGGER_TOKENS",
    "TRUNCATE_ARGS_TOKENS",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "IssueReport",
    "Preferences",
    "SecretEntry",
    "SecretFill",
    "SecretKind",
    "SecretNew",
    "SessionRecord",
    "Settings",
    "current_harness",
    "settings",
]

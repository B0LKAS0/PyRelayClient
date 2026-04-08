"""
Stores incoming TEXT packets for the GUI chat log.
Exposes chat_lines (list of {"name", "text", "recipient"} dicts) for the frontend.
Supports ignoring players by name (their messages are not added to chat_lines).
"""

from PluginManager import plugin, hook

# Last N chat lines for the GUI. Newest at end.
_MAX_CHAT_LINES = 200
chat_lines = []

# Names in this set have their chat messages filtered out (not shown).
ignored_names = set()


def add_ignored(name):
    """Add a player name to the ignore list. Their chat will not be shown."""
    n = (name or "").strip()
    if n:
        ignored_names.add(n)


def remove_ignored(name):
    """Remove a player name from the ignore list."""
    ignored_names.discard((name or "").strip())


def clear_chat():
    """Clear all chat lines (e.g. when user clicks Clear in the GUI)."""
    global chat_lines
    chat_lines = []


@plugin(active=True)
class ChatPlugin:
    """Append incoming TEXT packets to chat_lines for the frontend."""

    @hook("TEXT")
    def on_text(self, client, packet):
        global chat_lines
        name = (getattr(packet, "name", "") or "").strip()
        text = getattr(packet, "text", "") or ""
        recipient = getattr(packet, "recipient", "") or ""
        if not text:
            return packet
        if name in ignored_names:
            return packet
        line = {"name": name or "?", "text": text, "recipient": recipient}
        chat_lines.append(line)
        if len(chat_lines) > _MAX_CHAT_LINES:
            chat_lines.pop(0)
        return packet

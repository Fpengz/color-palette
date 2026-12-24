"""Messages sent to a run while it is still working."""

from __future__ import annotations

MAX_WAITING = 5


class Runs:
    """Hold unread operator messages per active run, in this process only."""

    def __init__(self) -> None:
        self._inboxes: dict[str, list[str]] = {}

    def open(self, run_id: str) -> bool:
        if run_id in self._inboxes:
            return False
        self._inboxes[run_id] = []
        return True

    def send(self, run_id: str, text: str) -> bool:
        """Return False when the run has ended or has too many unread messages."""
        inbox = self._inboxes.get(run_id)
        if inbox is None or len(inbox) >= MAX_WAITING:
            return False
        inbox.append(text)
        return True

    def take(self, run_id: str) -> list[str]:
        inbox = self._inboxes.get(run_id, [])
        messages = inbox.copy()
        inbox.clear()
        return messages

    def finish(self, run_id: str) -> bool:
        """Close a run unless a message arrived first. There is no await in between."""
        if self._inboxes.get(run_id):
            return False
        self.close(run_id)
        return True

    def close(self, run_id: str) -> None:
        self._inboxes.pop(run_id, None)


runs = Runs()

"""Subscribers and sent alerts, kept on a branch of a private repo."""

import json
import subprocess
import time
from pathlib import Path

KEEP_SENT_DAYS = 45


class StoreError(Exception):
    pass


class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.subscribers: dict[str, list[dict]] = self._read("subscribers.json")
        self.sent: dict[str, dict] = self._read("sent.json")

    def _read(self, name: str) -> dict:
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def _git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.folder), *args], capture_output=True, text=True)
        if done.returncode:
            raise StoreError(f"git {args[0]} failed")
        return done.stdout

    def save(self) -> None:
        cutoff = time.time() - KEEP_SENT_DAYS * 86400
        self.sent = {k: v for k, v in self.sent.items() if v["time"] >= cutoff}
        for name, data in (("subscribers.json", self.subscribers), ("sent.json", self.sent)):
            text = json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True)
            (self.folder / name).write_text(text + "\n", encoding="utf-8", newline="\n")
        self._git("add", "-A")
        if not self._git("status", "--porcelain"):
            return
        # Amending keeps no history, so a deleted address is really gone from the branch.
        self._git("commit", "-q", "--amend", "-m", "Current state")
        self._git("push", "-q", "--force-with-lease")

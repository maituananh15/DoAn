"""Private, thread-safe JSONL storage for completed conversations."""
import json
import os
from pathlib import Path
from threading import Lock


class HistoryLog:
    def __init__(self, path):
        self.path = Path(path)
        self._lock = Lock()

    def append(self, entry: dict):
        line = json.dumps(entry, ensure_ascii=False) + '\n'
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as output:
                os.fchmod(output.fileno(), 0o600)
                output.write(line)

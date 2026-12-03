"""Adapters connecting the robot gateway to the web SQLite store."""
import logging
from pathlib import Path
import sys
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from emily_web.store import EmilyStore


def load_store(path) -> 'EmilyStore':
    web_root = str(Path(__file__).resolve().parents[2] / 'web_demo')
    if web_root not in sys.path:
        sys.path.insert(0, web_root)
    from emily_web.store import EmilyStore

    return EmilyStore(path)


class StoreHistory:
    def __init__(self, store):
        self.store = store
        self._conversation_ids = {}
        self._lock = Lock()

    def append(self, entry: dict):
        try:
            with self._lock:
                device_id = entry['device_id']
                if entry.get('session_start'):
                    # A failed first write must not merge this wake into the last one.
                    self._conversation_ids.pop(device_id, None)
                conversation_id = self._conversation_ids.get(device_id)
                sources = entry.get('sources')
                if not isinstance(sources, list):
                    sources = []
                try:
                    conversation_id = self.store.record_robot_turn(
                        device_id, conversation_id, entry['question'], entry['answer'], sources)
                except ValueError:
                    if conversation_id is None:
                        raise
                    self._conversation_ids.pop(device_id, None)
                    conversation_id = self.store.record_robot_turn(
                        device_id, None, entry['question'], entry['answer'], sources)
                self._conversation_ids[device_id] = conversation_id
        except Exception as exc:
            logging.getLogger(__name__).warning('History store failed: %s', type(exc).__name__)


class StorePairing:
    def __init__(self, store):
        self.store = store

    def new_code(self, device_id) -> str:
        return self.store.new_pair_code(device_id)

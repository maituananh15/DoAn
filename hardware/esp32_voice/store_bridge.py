"""Adapters connecting the robot gateway to the web SQLite store."""
import logging
from pathlib import Path
import sys
from threading import Lock
from typing import TYPE_CHECKING

from refusal import is_refusal

if TYPE_CHECKING:
    from emily_web.store import EmilyStore


def load_store(path) -> 'EmilyStore':
    web_root = str(Path(__file__).resolve().parents[2] / 'web_demo')
    if web_root not in sys.path:
        sys.path.insert(0, web_root)
    from emily_web.store import EmilyStore

    return EmilyStore(path)


def outcome(answer: str) -> str:
    return 'tu_choi' if is_refusal(answer) else 'tra_loi'


class StoreHistory:
    def __init__(self, store):
        self.store = store
        try:
            store.fill_missing_status(outcome)
        except Exception as exc:
            logging.getLogger(__name__).warning('History upgrade failed: %s', type(exc).__name__)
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
                details = {'duration_ms': entry.get('duration_ms'), 'status': outcome(entry['answer'])}
                try:
                    conversation_id = self.store.record_robot_turn(
                        device_id, conversation_id, entry['question'], entry['answer'], sources, **details)
                except ValueError:
                    if conversation_id is None:
                        raise
                    self._conversation_ids.pop(device_id, None)
                    conversation_id = self.store.record_robot_turn(
                        device_id, None, entry['question'], entry['answer'], sources, **details)
                self._conversation_ids[device_id] = conversation_id
        except Exception as exc:
            logging.getLogger(__name__).warning('History store failed: %s', type(exc).__name__)

    def failed(self, entry: dict):
        """Ghi lượt hỏi robot không trả lời được vì lỗi; không thuộc cuộc trò chuyện nào."""
        try:
            self.store.record_robot_error(entry['device_id'], entry['question'], entry['reason'])
        except Exception as exc:
            logging.getLogger(__name__).warning('Failure log failed: %s', type(exc).__name__)


class StorePairing:
    def __init__(self, store):
        self.store = store

    def new_code(self, device_id) -> str:
        return self.store.new_pair_code(device_id)

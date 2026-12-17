"""Danh sách văn bản trong kho luật cho trang quản trị: chỉ đọc, không ghi vào Qdrant."""
from threading import Lock

from doc_names import document_name


class DocumentList:
    """Gom đoạn luật theo văn bản; chỉ đọc lại cả kho khi số đoạn thay đổi."""

    def __init__(self, client, collection):
        self.client, self.collection = client, collection
        self._lock = Lock()
        self._payload = None

    def payload(self) -> dict:
        with self._lock:
            total = self.client.count(collection_name=self.collection, exact=True).count
            if self._payload is None or self._payload['total_chunks'] != total:
                self._payload = {'success': True, 'total_chunks': total, 'documents': self._read()}
            return self._payload

    def _read(self) -> list[dict]:
        documents, offset = {}, None
        while True:
            page, offset = self.client.scroll(
                collection_name=self.collection, limit=1000, offset=offset,
                with_payload=['source_file', 'hl_tu', 'hl_den', 'loai_tl'], with_vectors=False)
            for point in page:
                payload = point.payload or {}
                name = payload.get('source_file') or ''
                document = documents.setdefault(name, {
                    'file': name, 'name': document_name(name), 'chunks': 0,
                    'start': payload.get('hl_tu') or 0, 'end': payload.get('hl_den') or 0,
                    'draft': payload.get('loai_tl') == 'du_thao'})
                document['chunks'] += 1
            if offset is None:
                return list(documents.values())

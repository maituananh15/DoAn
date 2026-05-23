# reset_collection.py — chạy 1 lần duy nhất để migrate schema
from qdrant_client import QdrantClient

client = QdrantClient("localhost", port=6333)
client.delete_collection("BHXH")
print("Đã xóa collection BHXH — chạy lại ingest_bhxh_v3.py")
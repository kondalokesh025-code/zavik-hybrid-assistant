from dataclasses import dataclass

from pymongo import DeleteOne, ReplaceOne

from ..config import DATABASE, DIMENSIONS, VECTOR_COLLECTION
from .catalog import SOURCES, vector_record


@dataclass
class SyncResult:
    refreshed: int = 0
    unchanged: int = 0
    deleted: int = 0


class VectorIndexer:
    """Reconcile derived vectors with the demo DB using a single sync worker."""

    def __init__(self, database, embeddings, tenant_ids):
        if database.name != DATABASE:
            raise ValueError(f"Vector sync requires the {DATABASE} database.")
        self.database = database
        self.embeddings = embeddings
        self.tenant_ids = tuple(tenant_ids)
        self.vectors = database[VECTOR_COLLECTION]

    def sync(self):
        summary = SyncResult()
        tenant_filter = {"tenantId": {"$in": list(self.tenant_ids)}}
        for collection, source in SOURCES.items():
            existing_scope = {**tenant_filter, "sourceCollection": collection}
            existing = {
                row["_id"]: row.get("contentHash")
                for row in self.vectors.find(existing_scope, {"contentHash": 1})
            }
            changed = []
            for row in self.database[collection].find(tenant_filter, source.projection()):
                document = vector_record(collection, row)
                if document is None:
                    continue
                previous = existing.pop(document["_id"], None)
                if previous == document["contentHash"]:
                    summary.unchanged += 1
                else:
                    changed.append(document)

            for start in range(0, len(changed), 32):
                self._write_batch(changed[start:start + 32], summary)

            if existing:
                deletes = [
                    DeleteOne({"_id": identity, **existing_scope, "contentHash": old_hash})
                    for identity, old_hash in existing.items()
                ]
                summary.deleted += self.vectors.bulk_write(deletes, ordered=False).deleted_count
        return summary

    def _write_batch(self, batch, summary):
        vectors = self.embeddings.embed_documents([document["text"] for document in batch])
        writes = []
        for document, vector in zip(batch, vectors, strict=True):
            if len(vector) != DIMENSIONS:
                raise ValueError(f"Expected {DIMENSIONS} embedding dimensions.")
            writes.append(ReplaceOne({"_id": document["_id"]}, {**document, "embedding": vector}, upsert=True))
        self.vectors.bulk_write(writes, ordered=False)
        summary.refreshed += len(writes)

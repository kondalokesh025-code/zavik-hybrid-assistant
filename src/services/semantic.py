from pymongo.errors import PyMongoError

from ..config import INDEX, VECTOR_COLLECTION
from ..core.models import Evidence
from ..core.permissions import PermissionService
from ..data.catalog import SOURCES, vector_record


class SearchUnavailable(RuntimeError):
    pass


class SemanticSearch:
    def __init__(self, database, embeddings):
        self.database = database
        self.embeddings = embeddings

    def search(self, query, user, sources, group=None, period=None, overview=False):
        scope = PermissionService.tenant_filter(user)
        groups = user.groups
        if group:
            PermissionService.require(user, group)
            groups = frozenset({group})
        if not sources or any(source not in SOURCES for source in sources):
            raise ValueError("Unknown semantic search source.")
        filters = [
            {"tenantId": {"$eq": user.tenant_id}},
            {"accessGroup": {"$in": sorted(groups)}},
            {"sourceCollection": {"$in": list(sources)}},
        ]
        if period:
            filters.append({"eventDate": period.bounds})
        pipeline = [
            {"$vectorSearch": {
                "index": INDEX, "path": "embedding", "numCandidates": 80, "limit": 12,
                "queryVector": self.embeddings.embed_query(query),
                "filter": {"$and": filters},
            }},
            {"$project": {
                "tenantId": 1, "accessGroup": 1, "sourceCollection": 1, "sourceId": 1,
                "contentHash": 1, "score": {"$meta": "vectorSearchScore"},
            }},
        ]
        try:
            matches = list(self.database[VECTOR_COLLECTION].aggregate(pipeline))
        except PyMongoError as error:
            raise SearchUnavailable(
                f"Atlas vector search failed ({type(error).__name__}). "
                "Check the rag_vector definition, readiness and permissions."
            ) from error

        result = []
        for hit in matches:
            collection = hit.get("sourceCollection")
            if (collection not in sources or hit.get("tenantId") != user.tenant_id
                    or hit.get("accessGroup") not in groups):
                continue
            if not overview and hit["score"] < 0.70:
                continue
            row = self.database[collection].find_one(
                {**scope, "_id": hit["sourceId"]}, SOURCES[collection].projection(),
            )
            current = vector_record(collection, row) if row else None
            if (not current or current["contentHash"] != hit.get("contentHash")
                    or current["accessGroup"] not in groups):
                continue
            event = current.get("eventDate")
            if period and (event is None or not period.start <= event.date() < period.end):
                continue

            if event:
                label = f"{current['title']} ({event.date()})"
            else:
                label = current["title"]
            result.append(Evidence(label, current["answer"][:2000], f"{collection}/{row['_id']}"))
            if len(result) >= (6 if overview else 3):
                break
        return result

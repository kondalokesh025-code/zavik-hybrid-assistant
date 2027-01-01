import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

from ..config import EMBEDDING_MODEL
from .guides import guide_answer


PUBLIC_POLICIES = {
    "Work from home policy", "Leave rules", "Attendance and late marks",
}
POLICY_GROUPS = {
    "HR": "hr", "Finance": "accounting", "Sales": "sales",
    "Security": "security", "IT": "it", "Warehouse": "warehouse",
}


@dataclass(frozen=True)
class Source:
    title: str
    body: str
    group: str | None
    date_field: str | None = None
    status_field: str | None = None

    def projection(self):
        keys = {"_id", "tenantId", self.title, self.body}
        if self.date_field:
            keys.add(self.date_field)
        if self.status_field:
            keys.add(self.status_field)
        if self.group is None:
            keys.add("category")
        if self.body == "steps":
            keys.update({"note", "searchTerms", "accessGroup"})
        return dict.fromkeys(keys, 1)


SOURCES = {
    "kbarticles": Source("title", "content", None),
    "crmcalls": Source("subject", "notes", "sales", "callDate", "outcome"),
    "crmmeetings": Source("title", "notes", "sales", "startTime", "status"),
    "projecttasks": Source("title", "description", "projects", "createdAt"),
    "user_guides": Source("title", "steps", "common"),
}


def vector_record(collection, row):
    source = SOURCES[collection]
    title = str(row.get(source.title) or "").strip()
    group = source.group
    if collection == "kbarticles":
        category = row.get("category")
        group = "common" if category == "HR" and title in PUBLIC_POLICIES else POLICY_GROUPS.get(category)
    if not title or not group or not row.get("tenantId"):
        return None

    if collection == "user_guides":
        steps = row.get("steps")
        if (row.get("accessGroup") != "common" or not isinstance(steps, list)
                or not steps or not all(isinstance(step, str) and step.strip() for step in steps)):
            return None
        answer = guide_answer(row)
        search_text = f"{title}\n{row.get('searchTerms', '')}"
    else:
        answer = str(row.get(source.body) or "").strip()
        if not answer:
            return None
        if source.status_field and row.get(source.status_field):
            answer = f"{source.status_field.capitalize()}: {row[source.status_field]}. {answer}"
        search_text = f"{title}\n{answer}"
    event_date = row.get(source.date_field)

    document = {
        "_id": f"{collection}:{row['_id']}",
        "tenantId": row["tenantId"],
        "accessGroup": group,
        "sourceCollection": collection,
        "sourceId": row["_id"],
        "title": title,
        "text": search_text,
        "answer": answer,
        "embeddingModel": EMBEDDING_MODEL,
    }
    if isinstance(event_date, datetime):
        document["eventDate"] = event_date
    encoded = json.dumps(document, sort_keys=True, default=str).encode("utf-8")
    document["contentHash"] = hashlib.sha256(encoded).hexdigest()
    return document

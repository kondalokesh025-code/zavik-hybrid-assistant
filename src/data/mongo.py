from pymongo import MongoClient, UpdateOne

from ..config import DATABASE
from .guides import guide_records


def connect(uri):
    if not uri:
        raise ValueError("Set MONGODB_URI in the project .env file.")
    return MongoClient(uri, serverSelectionTimeoutMS=10_000)


def seed_demo(database, collections, tenants):
    if database.name != DATABASE:
        raise ValueError(f"Demo seed requires the {DATABASE} database.")
    collections = {**collections, "user_guides": guide_records(tenants)}
    added = 0
    for source, rows in collections.items():
        if not rows:
            continue
        operations = [
            UpdateOne({"_id": row["_id"]}, {"$setOnInsert": row}, upsert=True)
            for row in rows
        ]
        added += database[source].bulk_write(operations, ordered=False).upserted_count
    return added

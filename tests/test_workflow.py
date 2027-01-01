"""Run with python -m unittest discover -s tests -v."""
import contextlib
import importlib.util
import io
import json
import sys
import threading
import types
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch


# Keep this workbook-backed test suite runnable without network dependencies.
# With PyMongo installed, the same tests use its actual write-operation objects.
if importlib.util.find_spec("pymongo") is None:
    pymongo = types.ModuleType("pymongo")
    pymongo_errors = types.ModuleType("pymongo.errors")
    pymongo_operations = types.ModuleType("pymongo.operations")
    pymongo_errors.PyMongoError = type("PyMongoError", (Exception,), {})
    pymongo.MongoClient = None
    for name in ("ReplaceOne", "UpdateOne", "DeleteOne"):
        def operation(query, document=None, upsert=False, _name=name):
            return types.SimpleNamespace(
                _kind=_name, _filter=query, _doc=document, _upsert=upsert,
            )
        setattr(pymongo, name, operation)
    pymongo_operations.SearchIndexModel = object
    sys.modules.update({"pymongo": pymongo, "pymongo.errors": pymongo_errors,
                        "pymongo.operations": pymongo_operations})

from src.cli import chat, parser, run_demo
from src.config import DATABASE, Settings
from src.core.permissions import PermissionService
from src.core.router import QueryRouter
from src.data.indexer import VectorIndexer
from src.data.mongo import seed_demo
from src.data.workbook import Workbook
from src.services.assistant import Assistant
from src.services.generation import GeminiGenerator, OllamaGenerator
from src.services.semantic import SemanticSearch
from src.services.structured import StructuredQueries


def matches(row, filters):
    for key, condition in filters.items():
        if key == "$and":
            if not all(matches(row, clause) for clause in condition):
                return False
            continue
        value = row.get(key)
        if not isinstance(condition, dict):
            if value != condition:
                return False
            continue
        for operator, expected in condition.items():
            if operator == "$in" and value not in expected:
                return False
            if operator == "$eq" and value != expected:
                return False
            if operator == "$gte" and (value is None or value < expected):
                return False
            if operator == "$lt" and (value is None or value >= expected):
                return False
    return True


class Cursor(list):
    def sort(self, key, direction):
        return Cursor(sorted(self, key=lambda row: row[key], reverse=direction < 0))

    def limit(self, count):
        return Cursor(self[:count])


class MemoryCollection:
    def __init__(self):
        self.rows = {}
        self.searches = []

    def find(self, filters, projection=None):
        selected = Cursor()
        for row in self.rows.values():
            if matches(row, filters):
                keys = set(projection or row) | {"_id"}
                selected.append({key: row[key] for key in keys if key in row})
        return selected

    def find_one(self, filters, projection=None, sort=None):
        selected = self.find(filters, projection)
        if sort:
            selected = selected.sort(*sort[0])
        return selected[0] if selected else None

    def count_documents(self, filters):
        return len(self.find(filters))

    def bulk_write(self, operations, ordered=False):
        result = types.SimpleNamespace(upserted_count=0, deleted_count=0)
        for op in operations:
            kind = getattr(op, "_kind", type(op).__name__)
            key = op._filter["_id"]
            current = self.rows.get(key)
            if kind == "DeleteOne":
                if current and matches(current, op._filter):
                    del self.rows[key]
                    result.deleted_count += 1
            elif kind == "ReplaceOne":
                self.rows[key] = op._doc.copy()
            elif kind == "UpdateOne" and current is None:
                self.rows[key] = op._doc["$setOnInsert"].copy()
                result.upserted_count += 1
        return result

    def aggregate(self, pipeline):
        search = pipeline[0]["$vectorSearch"]
        self.searches.append(search)
        results = []
        for row in self.find(search["filter"]):
            score = sum(a * b for a, b in zip(row["embedding"], search["queryVector"]))
            results.append({**row, "score": max(0.2, min(0.99, score))})
        return sorted(results, key=lambda row: row["score"], reverse=True)[:search["limit"]]


class MemoryDatabase(dict):
    name = DATABASE

    def __missing__(self, collection):
        self[collection] = MemoryCollection()
        return self[collection]


class FixtureEmbeddings:
    def __init__(self):
        self.embedded = 0

    def embed_query(self, question):
        q = question.lower()
        index = 0
        if any(word in q for word in ("work from home", "wfh")):
            index = 1
        elif "profile" in q:
            index = 2
        elif "working duration" in q or "time was i on duty" in q:
            index = 3
        elif any(word in q for word in ("payment terms", "invoices are due")):
            index = 4
        vector = [0.0] * 384
        vector[index] = 1.0
        return vector

    def embed_documents(self, texts):
        self.embedded += len(texts)
        return [self.embed_query(text) for text in texts]


class CaptureGenerator:
    def __init__(self):
        self.calls = []

    def generate(self, question, evidence, **options):
        self.calls.append((question, evidence))
        return "Generated from authorized facts and notes."


class WorkflowTests(unittest.TestCase):
    today = date(2026, 11, 18)
    question = "What happened yesterday with sales?"

    @classmethod
    def setUpClass(cls):
        workbook = Workbook()
        cls.sample = workbook.load()
        cls.tenants = workbook.tenants()

    def setUp(self):
        self.db = MemoryDatabase()
        self.embeddings = FixtureEmbeddings()
        seed_demo(self.db, self.sample, self.tenants.values())
        self.indexer = VectorIndexer(self.db, self.embeddings, self.tenants.values())
        self.indexer.sync()
        self.permissions = PermissionService(self.db)
        self.router = QueryRouter(self.embeddings)
        self.generator = CaptureGenerator()
        self.assistant = Assistant(
            self.permissions, self.router, StructuredQueries(self.db),
            SemanticSearch(self.db, self.embeddings), self.generator,
        )
        self.tenant = self.tenants["A"]
        self.sales = self.permissions.load(self.tenant, "EMP-003")

    def test_hybrid_uses_same_date_for_facts_and_notes(self):
        answer = self.assistant.ask(self.question, self.sales, self.today)
        self.assertEqual(answer.route, "hybrid")
        by_label = {e.label: e.text for e in answer.evidence}
        self.assertEqual(by_label["Calls logged"], "1 for 2026-11-17.")
        self.assertIn("1 for 2026-11-17", by_label["Meeting records"])
        self.assertTrue(any("Wants 45 days to pay" in e.text for e in answer.evidence))
        self.assertTrue(all("2026-11-17" in e.label for e in answer.evidence if "/" in e.source))
        self.assertEqual(len(self.generator.calls), 1)

    def test_access_refreshed_and_denied_before_retrieval(self):
        hr = self.permissions.load(self.tenant, "EMP-002")
        manager = self.permissions.load(self.tenant, "EMP-001")
        self.assertEqual(self.assistant.ask(self.question, manager, self.today).route, "hybrid")
        searches = len(self.db["rag_documents"].searches)
        for user in (hr, self.permissions.load(self.tenant, "EMP-004")):
            with self.assertRaises(PermissionError):
                self.assistant.ask(self.question, user, self.today)
        self.db["users"].rows[self.sales.id]["department"] = "Human Resources"
        with self.assertRaises(PermissionError):
            self.assistant.ask(self.question, self.sales, self.today)
        self.assertEqual(len(self.db["rag_documents"].searches), searches)
        self.assertEqual(len(self.generator.calls), 1)

    def test_seed_and_sync_are_incremental_and_skip_stale_note(self):
        self.assertEqual(self.indexer.sync().unchanged, 210)
        collection = self.db["crmmeetings"]
        row = next(row for row in collection.rows.values()
                   if row["tenantId"] == self.tenant and row["startTime"].date() == date(2026, 11, 17))
        row["notes"] = "The customer accepted the standard terms."
        self.assertEqual(seed_demo(self.db, self.sample, self.tenants.values()), 0)
        answer = self.assistant.ask(self.question, self.sales, self.today)
        self.assertFalse(any(row["_id"] in e.source for e in answer.evidence))
        self.assertEqual(self.indexer.sync().refreshed, 1)
        answer = self.assistant.ask(self.question, self.sales, self.today)
        self.assertTrue(any("accepted the standard terms" in e.text for e in answer.evidence))
        del collection.rows[row["_id"]]
        self.assertEqual(self.indexer.sync().deleted, 1)
        self.assertEqual(self.indexer.sync().refreshed, 0)

    def test_tenant_policy_and_guide_are_scoped(self):
        policy = "What is our work from home policy?"
        for alias, expected in (("A", "1 days"), ("B", "2 days")):
            tenant = self.tenants[alias]
            row = self.db["users"].find_one({"tenantId": tenant, "status": "ACTIVE"})
            employee = self.permissions.load(tenant, row["employeeId"])
            answer = self.assistant.ask(policy, employee, self.today)
            self.assertTrue(any(expected in e.text for e in answer.evidence))
            self.assertFalse(any(("2 days" if alias == "A" else "1 days") in e.text for e in answer.evidence))
        guide = self.assistant.ask("How do I change my profile picture?", self.sales, self.today)
        self.assertTrue(any("camera icon" in e.text for e in guide.evidence))

    def test_query_only_keeps_counts_exact(self):
        question = "How many sales calls did we make yesterday?"
        answer = self.assistant.ask(question, self.sales, self.today)
        self.assertEqual(answer.route, "query")
        self.assertEqual(len(answer.evidence), 1)
        self.assertIn("1 for 2026-11-17", answer.text)
        self.assertEqual(self.generator.calls, [])

    def test_cli_showcase_and_model_switch(self):
        args = parser().parse_args(["chat", "--tenant", "A", "--user", "EMP-003",
                                    "--as-of", "2026-11-18", "--provider", "ollama"])
        self.assertEqual(args.as_of, self.today)
        with contextlib.redirect_stdout(io.StringIO()) as terminal:
            run_demo(self.assistant, self.tenants, full=True)
        self.assertIn("PASS", terminal.getvalue())
        self.assertIn("Access denied", terminal.getvalue())

        settings = Settings("", "", "demo-gemini", "demo-ollama", "ollama")
        commands = ["/provider gemini", "/model selected-gemini",
                    "/provider ollama", "/model selected-ollama", "/exit"]
        with patch("builtins.input", side_effect=commands), contextlib.redirect_stdout(io.StringIO()) as terminal:
            chat(self.assistant, self.sales, settings, "ollama", self.today, False)
        self.assertIn("Provider set to gemini", terminal.getvalue())
        self.assertIsInstance(self.assistant.generator, OllamaGenerator)
        self.assertEqual(self.assistant.generator.model, "selected-ollama")

    def test_date_parser_and_semantic_intent(self):
        plan = self.router.route("How many hours did I work day before yesterday?", self.today)
        self.assertEqual(plan.period.start, date(2026, 11, 16))
        plan = self.router.route("What happened with sales on 17 November 2026?", self.today)
        self.assertEqual(plan.period.start, date(2026, 11, 17))
        self.assertEqual(self.router.route("Summarize sales yesterday and today", self.today).mode, "clarify")
        plan = self.router.route("How much time was I on duty yesterday?", self.today)
        self.assertEqual(plan.action, "attendance")
        self.assertIn("intent cosine", plan.route_reason)


class ProviderTests(unittest.TestCase):
    def test_ollama_request_uses_local_chat_endpoint(self):
        collected = []
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                collected.append((self.path, payload))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"message":{"content":"Local answer"}}')

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                generator = OllamaGenerator("local-model", f"http://127.0.0.1:{server.server_port}/api/chat")
                self.assertEqual(generator.generate("Test question", []), "Local answer")
            finally:
                server.shutdown()
                worker.join()
        path, payload = collected[0]
        self.assertEqual(path, "/api/chat")
        self.assertEqual(payload["model"], "local-model")
        self.assertFalse(payload["stream"])

    def test_gemini_passes_the_selected_model_and_grounded_prompt(self):
        calls = []

        def generate_content(**kwargs):
            calls.append(kwargs)
            return types.SimpleNamespace(text="Gemini answer")

        def options(**kwargs):
            return kwargs

        class Client:
            def __init__(self, **kwargs):
                self.models = types.SimpleNamespace(generate_content=generate_content)

        genai = types.ModuleType("google.genai")
        genai.Client = Client
        genai.types = types.SimpleNamespace(HttpOptions=options, GenerateContentConfig=options)
        google = types.ModuleType("google")
        google.genai = genai
        with patch.dict(sys.modules, {"google": google, "google.genai": genai}):
            result = GeminiGenerator("test-key", "selected-model").generate("Test question", [])
        self.assertEqual(result, "Gemini answer")
        self.assertEqual(calls[0]["model"], "selected-model")
        self.assertNotIn("test-key", calls[0]["contents"])


if __name__ == "__main__":
    unittest.main()

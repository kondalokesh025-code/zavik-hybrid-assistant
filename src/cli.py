import argparse
import json
import time
from datetime import date

from pymongo.errors import PyMongoError
from pymongo.operations import SearchIndexModel

from .config import DATABASE, INDEX, PROVIDERS, ROOT, TENANT_ALIASES, VECTOR_COLLECTION, Settings
from .core.models import Answer
from .core.permissions import PermissionService
from .core.router import QueryRouter
from .data.catalog import SOURCES
from .data.indexer import VectorIndexer
from .data.mongo import connect, seed_demo
from .data.workbook import Workbook
from .services.assistant import Assistant
from .services.embeddings import MiniLMEmbeddings
from .services.generation import make_generator
from .services.semantic import SemanticSearch
from .services.structured import StructuredQueries


def add_model_flags(command):
    command.add_argument("--provider", choices=PROVIDERS)
    command.add_argument("--model", help="The selected provider's model tag")
    command.add_argument("--trace", action="store_true", help="Show authorized evidence")


def parser():
    root = argparse.ArgumentParser(description="ZAVIK hybrid assistant")
    commands = root.add_subparsers(dest="command", required=True)
    for name, description in {
        "check": "Test Atlas connectivity",
        "summary": "Count workbook records",
        "tenants": "List sample tenant IDs",
        "ingest": "Insert missing sample rows and sync vectors",
        "sync": "Refresh changed vectors from MongoDB",
    }.items():
        commands.add_parser(name, help=description)

    index = commands.add_parser("index", help="Show the Atlas Vector Search index status")
    index.add_argument("--apply", action="store_true", help="Create or update the demo vector index")
    watch = commands.add_parser("watch", help="Sync vector changes repeatedly")
    watch.add_argument("--interval", type=int, default=30, help="Seconds between scans")
    users = commands.add_parser("users", help="List active demo employees")
    users.add_argument("--tenant", choices=TENANT_ALIASES, required=True)

    for name in ("ask", "chat", "search"):
        command = commands.add_parser(name)
        command.add_argument("--tenant", choices=TENANT_ALIASES, required=True)
        command.add_argument("--user", required=True, help="Employee ID, for example EMP-003")
        if name in {"ask", "chat"}:
            add_model_flags(command)
            command.add_argument("--as-of", type=date.fromisoformat, help="Reference date for a reproducible demo")
        if name in {"ask", "search"}:
            command.add_argument("question")
        if name == "search":
            command.add_argument("--source", choices=SOURCES)

    demo = commands.add_parser("demo", help="Run the sales and access-control showcase")
    add_model_flags(demo)
    demo.add_argument("--full", action="store_true", help="Include tenant policy and software guide checks")
    return root


def vector_index(database, apply):
    collection = database[VECTOR_COLLECTION]
    current = next(iter(collection.list_search_indexes(INDEX)), None)
    if apply:
        definition = json.loads((ROOT / "vector_index.json").read_text(encoding="utf-8"))
        if current is None:
            collection.create_search_index(SearchIndexModel(name=INDEX, type="vectorSearch", definition=definition))
            print(f"Requested creation of {INDEX}. Run index to check readiness.")
        elif current.get("latestDefinition") == definition:
            print(f"{INDEX} already has the requested definition.")
        else:
            collection.update_search_index(INDEX, definition)
            print(f"Requested update to {INDEX}. Wait for the updated definition to become ready.")
        return
    if current:
        fields = current.get("latestDefinition", {}).get("fields", [])
        print(f"{INDEX} · {current.get('status')} · queryable={current.get('queryable')}")
        print("Fields " + ", ".join(field["path"] for field in fields))
    else:
        print(f"{INDEX} is missing. Use index --apply or update it in Atlas.")


def print_answer(answer, trace=False):
    print(f"\n[{answer.route}] {answer.text}")
    if answer.evidence:
        print("\nEvidence")
        for number, item in enumerate(answer.evidence, start=1):
            line = f"[{number}] {item.label} — {item.source}"
            if trace:
                line += f"\n    {item.text}"
            print(line)


def chat(assistant, identity, settings, provider, today, trace):
    model = getattr(assistant.generator, "model", "stored evidence")
    print(f"Chat for {identity.name} ({identity.department}) · {provider} · {model}")
    print("Enter a question, /provider gemini|ollama|evidence, /model MODEL, or /exit.")
    while True:
        try:
            question = input("\nYou> ").strip()
        except EOFError:
            break
        if question in {"/exit", "/quit", "quit", "exit"}:
            break
        if question.startswith("/"):
            command, _, value = question.partition(" ")
            value = value.strip()
            if command == "/provider" and value in PROVIDERS:
                assistant.generator = make_generator(settings, value)
                provider = value
                model = getattr(assistant.generator, "model", "stored evidence")
                print(f"Provider set to {provider} · {model}.")
            elif command == "/model" and value and provider != "evidence":
                assistant.generator = make_generator(settings, provider, value)
                print(f"{provider} model set to {value}.")
            else:
                print("Use /provider gemini|ollama|evidence, /model MODEL, or /exit.")
            continue
        if not question:
            continue
        try:
            print_answer(assistant.ask(question, identity, today), trace)
        except PermissionError as error:
            print(f"Access denied. {error}")
        except PyMongoError as error:
            print(f"Atlas request failed ({type(error).__name__}). Check connectivity and database permissions.")


def run_demo(assistant, tenants, full=False, trace=False):
    company = tenants["A"]
    today = date(2026, 11, 18)
    question = "What happened yesterday with sales?"
    for employee_id, role in [("EMP-003", "Sales"), ("EMP-002", "HR"), ("EMP-001", "Management")]:
        identity = assistant.permissions.load(company, employee_id)
        print(f"\n{role} · {question} · as of {today}")
        try:
            answer = assistant.ask(question, identity, today)
        except PermissionError:
            if role != "HR":
                raise
            print("Access denied.")
            continue
        if role == "HR":
            raise RuntimeError("HR unexpectedly received a sales response.")
        print_answer(answer, trace)
        notes = [item for item in answer.evidence if "/" in item.source]
        if answer.route != "hybrid" or not notes:
            raise RuntimeError("Both sales facts and vector notes are required for this demo. Check sync and index readiness.")
    if full:
        for alias in ("A", "B"):
            with_scope = tenants[alias]
            employees = assistant.permissions.database["users"]
            row = employees.find_one(
                {"tenantId": with_scope, "status": "ACTIVE"},
                {"employeeId": 1}, sort=[("employeeId", 1)],
            )
            if row is None:
                raise RuntimeError(f"No active sample users found for tenant {alias}.")
            identity = assistant.permissions.load(with_scope, row["employeeId"])
            print(f"\nCompany {alias}")
            answer = assistant.ask("What is our work from home policy?", identity, today)
            if not answer.evidence:
                raise RuntimeError("Expected a tenant policy.")
            print_answer(answer, trace)
        identity = assistant.permissions.load(company, "EMP-002")
        answer = assistant.ask("How do I change my profile picture?", identity, today)
        if not answer.evidence:
            raise RuntimeError("Expected a profile-picture guide.")
        print_answer(answer, trace)
    print("\nPASS · sales hybrid retrieval and department checks")


def run(args):
    workbook = Workbook()
    if args.command == "summary":
        rows = workbook.load()
        print(f"{sum(map(len, rows.values())):,} sample records across {len(rows)} collections")
        return
    if args.command == "tenants":
        for alias, tenant_id in workbook.tenants().items():
            print(f"{alias} {tenant_id}")
        return

    settings = Settings.load()
    with connect(settings.mongo_uri) as client:
        client.admin.command("ping")
        if args.command == "check":
            print("Connected to MongoDB Atlas.")
            return
        database = client[DATABASE]
        if args.command == "index":
            vector_index(database, args.apply)
            return
        tenants = workbook.tenants()
        if args.command == "users":
            rows = database["users"].find(
                {"tenantId": tenants[args.tenant], "status": "ACTIVE"},
                {"employeeId": 1, "name": 1, "department": 1},
            ).sort("employeeId", 1)
            for row in rows:
                print(f"{row['employeeId']} · {row['name']} · {row['department']}")
            return
        embeddings = MiniLMEmbeddings()
        if args.command in {"ingest", "sync", "watch"}:
            if args.command == "ingest":
                added = seed_demo(database, workbook.load(), tenants.values())
                print(f"Inserted {added} missing sample records.")
            indexer = VectorIndexer(database, embeddings, tenants.values())
            if args.command == "watch" and args.interval < 1:
                raise ValueError("Set --interval to at least one second.")
            while True:
                try:
                    result = indexer.sync()
                except PyMongoError as error:
                    if args.command != "watch":
                        raise
                    print(f"Sync failed ({type(error).__name__}); retrying in {args.interval} seconds.", flush=True)
                else:
                    print(f"Vectors refreshed {result.refreshed} · unchanged {result.unchanged} · removed {result.deleted}",
                          flush=True)
                if args.command != "watch":
                    return
                time.sleep(args.interval)

        permissions = PermissionService(database)
        semantic = SemanticSearch(database, embeddings)
        if args.command == "search":
            identity = permissions.load(tenants[args.tenant], args.user)
            sources = (args.source,) if args.source else tuple(SOURCES)
            group = SOURCES[args.source].group if args.source else None
            evidence = semantic.search(args.question, identity, sources, group=group)
            print_answer(Answer("Vector search results" if evidence else "No matching records.", "semantic", evidence), True)
            return

        configured_provider = "evidence" if args.command == "demo" else settings.provider
        provider = args.provider or configured_provider
        generator = make_generator(settings, provider, args.model)
        assistant = Assistant(permissions, QueryRouter(embeddings), StructuredQueries(database), semantic, generator)
        if args.command == "demo":
            run_demo(assistant, tenants, args.full, args.trace)
            return
        identity = permissions.load(tenants[args.tenant], args.user)
        today = args.as_of
        if args.command == "ask":
            print_answer(assistant.ask(args.question, identity, today), args.trace)
        else:
            chat(assistant, identity, settings, provider, today, args.trace)


def main():
    args = parser().parse_args()
    try:
        run(args)
    except KeyboardInterrupt:
        print("\nStopped.")
    except PermissionError as error:
        raise SystemExit(f"Access denied. {error}") from None
    except PyMongoError as error:
        raise SystemExit(f"Atlas request failed ({type(error).__name__}). Check connectivity, index and database permissions.") from None
    except (ValueError, RuntimeError) as error:
        raise SystemExit(str(error)) from None

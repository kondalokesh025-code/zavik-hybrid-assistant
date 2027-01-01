# ZAVIK hybrid assistant

Run the terminal showcase with the supplied sample workbook and your MongoDB Atlas demo database. Gemini and Ollama use the same routed and permission-checked evidence. The interactive switch changes the answer model for subsequent questions.

## Setup in PowerShell

Open the extracted folder. Use Python 3.11 or 3.12 and activate your virtual environment.

```powershell
py -3.12 -m venv virenv
.\virenv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Fill in `MONGODB_URI` with the URI from your last prototype. Keep `.env` local. Set `GEMINI_API_KEY` for Gemini. The provider and model tags can be changed in `.env` or from the terminal.

```dotenv
LLM_PROVIDER=ollama
OLLAMA_MODEL=gemma4:e2b
GEMINI_MODEL=gemini-3.8-flash
```

For local generation, install and open Ollama, then download the example model. Set `OLLAMA_MODEL` to another installed tag if you prefer.

```powershell
ollama pull gemma4:e2b
ollama list
```

Ollama serves generation on `127.0.0.1:11434`. MiniLM also runs locally after its first download. MongoDB Atlas remains the database and vector search service in every mode. Ollama supports a local-only server setting through `OLLAMA_NO_CLOUD=1` or `disable_ollama_cloud` in its server configuration. Restart Ollama after changing the server setting. [Ollama quickstart](https://docs.ollama.com/quickstart) · [Ollama FAQ](https://docs.ollama.com/faq)

## Seed or upgrade the demo database

```powershell
python -m src.main check
python -m src.main ingest
python -m src.main index --apply
python -m src.main index
```

The project uses `zavik_rag_demo.rag_documents` and `rag_vector` from the previous prototype. `ingest` inserts missing sample records and keeps edits to existing records. It updates derived vectors from the current database. The clean workbook produces 210 vector documents from 200 source rows and 10 guide entries. `index --apply` requests the one-time creation or update with the new `eventDate` filter. Wait for the updated index to show `READY` and `queryable=True`. If the Atlas database user lacks index-management permissions, use the Atlas UI to apply `vector_index.json` to `rag_vector`. [PyMongo search indexes](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/indexes/)

## Showcase

```powershell
python -m src.main demo --full
python -m src.main chat --tenant A --user EMP-003 --as-of 2026-11-18 --provider ollama --trace
```

In chat, enter the following lines one at a time. `/model TAG` selects another model for the current provider. `/provider evidence` shows the evidence directly and works without either answer model.

```text
What happened yesterday with sales?
/provider gemini
What happened yesterday with sales?
/provider ollama
How do I change my profile picture?
/exit
```

The frozen reference date makes **yesterday** resolve to 17 November 2026, a date covered by the supplied workbook. Omit `--as-of` for the current India calendar date. The workbook has sparse demo data and a fresh date can have zero records. Use a single question with either provider as follows.

```powershell
python -m src.main ask --tenant A --user EMP-003 --provider gemini --trace "What happened with sales on 2026-11-17?"
python -m src.main ask --tenant A --user EMP-002 "What happened with sales on 2026-11-17?"
```

| Sample account | Access shown in the showcase |
|---|---|
| EMP-003 Sales | Reads Company A CRM facts and notes |
| EMP-002 HR | Sales summary is denied |
| EMP-001 Management | Reads approved groups within Company A |
| EMP-004 Accounts | Reads approved accounting data |

### Request flow

1. `PermissionService` reloads the active employee, tenant and approved department groups on each question.
2. `QueryRouter` checks supported rules and uses MiniLM to compare unfamiliar phrasing to a small intent catalog. It asks for clarification on ambiguous intents or dates. Python calculates dates and validates the allowed action.
3. `StructuredQueries` runs built-in MongoDB operations with the tenant filter. An attendance request also uses the signed-in user's ID. The sales overview counts calls and meetings by their event times and counts newly created leads, quotes, orders and opportunities. Meeting status is available separately from the meeting count.
4. `SemanticSearch` prefilters on tenant, approved group, source and event period where applicable. It rechecks each hit against the current source record. A moved, deleted or edited record is skipped until the appropriate vector is available.
5. `Assistant` passes selected evidence to the active generator for hybrid and semantic answers. Exact counts and other query-only responses are rendered directly from the query result. Source references appear below the answer. Use `--trace` to inspect the actual evidence. If a provider is unavailable the terminal shows the authorized evidence and the provider error.

### Keeping the index up to date

```powershell
python -m src.main sync
python -m src.main watch --interval 30
```

Use one watcher for the demo database. Each scan reads the eligible sample records and compares their hashes. It embeds new and changed records in batches and removes vectors for deleted or declassified records. Atlas asynchronously picks up changes to the vector collection. A newly saved CRM event can therefore appear in a count before its note appears in semantic search. The watcher scans independently of chat and has no Gemini or Ollama dependency. Each question performs its reads against the configured database and index. [Atlas Vector Search overview](https://www.mongodb.com/docs/vector-search/)

### Fit into ZAVIK

The terminal employee selector uses synthetic demo users. In the real application, create the user context from the authenticated request and resolve the authorized company, module, department and individual record scopes from ZAVIK's backend. Use the same scope for exact queries and semantic retrieval. Connect supported exact actions to existing backend functions through the `StructuredQueries(existing_handlers=...)` mapping. Each callback receives the validated plan, user context and reference date. The answer service can be called by the existing chat endpoint after replacing the demo permission adapter and confirming the data contracts.

For a production dataset, confirm CRM ownership rules and cross-department access, use timezone-aware tenant dates and run a dedicated index worker driven by database changes or application events. Gemini receives the question and the authorized context, so use the sample workbook for this version and confirm the company policy before enabling Gemini for real records. Guide steps are based on the supplied screenshots and identify unverified steps.

### Code layout and verification

| Folder | Implementation |
|---|---|
| `src/core` | Typed user, plan and evidence models, permission service, date parser and intent router |
| `src/data` | Workbook reader, MongoDB seeding, source catalog and incremental vector worker |
| `src/services` | Exact queries, semantic retrieval, Gemini and Ollama adapters, assistant orchestration |
| `src/cli.py` | Model switch, chat, ingest, index management and demo commands |

```powershell
python -m unittest discover -s tests -v
```

The tests use the real workbook, a test database and embedding doubles, a mock Gemini client and a local Ollama-compatible HTTP endpoint. Live Atlas search and model generation are environment checks you can run from the showcase commands. The integration adapter still needs ZAVIK's real login and query interfaces.

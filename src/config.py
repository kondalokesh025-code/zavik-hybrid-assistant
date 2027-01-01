import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
WORKBOOK = ROOT / "data" / "ZAVIK_Sample_Data.xlsx"
DATABASE = "zavik_rag_demo"
VECTOR_COLLECTION = "rag_documents"
INDEX = "rag_vector"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DIMENSIONS = 384
TENANT_ALIASES = "ABCDE"
PROVIDERS = ("gemini", "ollama", "evidence")


@dataclass(frozen=True)
class Settings:
    mongo_uri: str = field(repr=False)
    gemini_key: str = field(repr=False)
    gemini_model: str
    ollama_model: str
    provider: str

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")
        provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
        if provider not in PROVIDERS:
            raise ValueError("Set LLM_PROVIDER to gemini, ollama, or evidence.")
        return cls(
            mongo_uri=os.getenv("MONGODB_URI", "").strip(),
            gemini_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip(),
            ollama_model=os.getenv("OLLAMA_MODEL", "gemma4:e2b").strip(),
            provider=provider,
        )

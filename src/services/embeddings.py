from ..config import EMBEDDING_MODEL


class MiniLMEmbeddings:
    """Load the model only when the first embedding is needed."""

    def __init__(self):
        self._model = None

    @property
    def model(self):
        if self._model is None:
            from langchain_huggingface import HuggingFaceEmbeddings

            self._model = HuggingFaceEmbeddings(
                model_name=EMBEDDING_MODEL,
                model_kwargs={"device": "cpu"},
            )
        return self._model

    def embed_documents(self, texts):
        return self.model.embed_documents(texts)

    def embed_query(self, text):
        return self.model.embed_query(text)

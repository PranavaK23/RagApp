"""
Core RAG engine: embeddings (fastembed), vector store (ChromaDB),
retrieval, and generation (Groq LLM).
"""
import os
import uuid
import time
from typing import Optional

import chromadb
from fastembed import TextEmbedding
from groq import Groq

from document_loader import load_document, chunk_text

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
CHROMA_DIR = os.path.join(DATA_DIR, "chroma_db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(CHROMA_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"  # fast, lightweight, no torch dependency
GROQ_MODEL_NAME = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")


class RAGEngine:
    def __init__(self):
        print("Loading embedding model (fastembed)...")
        self.embedder = TextEmbedding(model_name=EMBEDDING_MODEL_NAME)

        print("Connecting to ChromaDB...")
        self.chroma_client = chromadb.PersistentClient(path=CHROMA_DIR)
        self.collection = self.chroma_client.get_or_create_collection(
            name="knowledge_base",
            metadata={"hnsw:space": "cosine"},
        )

        groq_api_key = os.environ.get("GROQ_API_KEY")
        self.groq_client = Groq(api_key=groq_api_key) if groq_api_key else None

        # In-memory conversation histories, keyed by session id
        self.sessions: dict[str, list[dict]] = {}

    # ---------------------------------------------------------------- #
    # Document ingestion
    # ---------------------------------------------------------------- #
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [vec.tolist() for vec in self.embedder.embed(texts)]

    def add_document(self, file_path: str, filename: str) -> dict:
        text = load_document(file_path)
        chunks = chunk_text(text, chunk_size=1000, overlap=150)

        if not chunks:
            return {"filename": filename, "chunks_added": 0, "status": "empty_document"}

        doc_id = str(uuid.uuid4())[:8]
        embeddings = self.embed_texts(chunks)

        ids = [f"{doc_id}-{i}" for i in range(len(chunks))]
        metadatas = [
            {
                "source": filename,
                "chunk_index": i,
                "doc_id": doc_id,
                "uploaded_at": time.time(),
            }
            for i in range(len(chunks))
        ]

        self.collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=chunks,
            metadatas=metadatas,
        )

        return {"filename": filename, "chunks_added": len(chunks), "status": "ok", "doc_id": doc_id}

    def list_documents(self) -> list[dict]:
        """Return unique documents currently in the knowledge base."""
        data = self.collection.get(include=["metadatas"])
        seen = {}
        for meta in data["metadatas"]:
            doc_id = meta["doc_id"]
            if doc_id not in seen:
                seen[doc_id] = {
                    "doc_id": doc_id,
                    "filename": meta["source"],
                    "uploaded_at": meta["uploaded_at"],
                    "chunk_count": 0,
                }
            seen[doc_id]["chunk_count"] += 1
        return sorted(seen.values(), key=lambda d: d["uploaded_at"], reverse=True)

    def delete_document(self, doc_id: str) -> int:
        existing = self.collection.get(where={"doc_id": doc_id})
        ids = existing["ids"]
        if ids:
            self.collection.delete(ids=ids)
        return len(ids)

    def clear_all(self):
        self.chroma_client.delete_collection("knowledge_base")
        self.collection = self.chroma_client.get_or_create_collection(
            name="knowledge_base",
            metadata={"hnsw:space": "cosine"},
        )

    # ---------------------------------------------------------------- #
    # Retrieval
    # ---------------------------------------------------------------- #
    def retrieve(self, query: str, top_k: int = 4) -> list[dict]:
        if self.collection.count() == 0:
            return []

        query_embedding = self.embed_texts([query])[0]
        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, self.collection.count()),
            include=["documents", "metadatas", "distances"],
        )

        retrieved = []
        for doc, meta, dist in zip(
            results["documents"][0], results["metadatas"][0], results["distances"][0]
        ):
            retrieved.append({
                "text": doc,
                "source": meta["source"],
                "chunk_index": meta["chunk_index"],
                "similarity": round(1 - dist, 4),  # cosine distance -> similarity
            })
        return retrieved

    # ---------------------------------------------------------------- #
    # Generation
    # ---------------------------------------------------------------- #
    def _build_prompt(self, query: str, contexts: list[dict], history: list[dict]) -> list[dict]:
        if contexts:
            context_block = "\n\n".join(
                f"[Source {i + 1}: {c['source']}, chunk {c['chunk_index']}]\n{c['text']}"
                for i, c in enumerate(contexts)
            )
            system_prompt = (
                "You are a helpful assistant that answers questions using ONLY the "
                "provided context from the user's knowledge base. "
                "Always cite which source(s) you used, like [Source 1], [Source 2], etc. "
                "If the context does not contain enough information to answer, say so honestly "
                "instead of making things up.\n\n"
                f"CONTEXT:\n{context_block}"
            )
        else:
            system_prompt = (
                "You are a helpful assistant. No relevant documents were found in the "
                "knowledge base for this query, so let the user know and answer generally "
                "if you can, making clear you are not using the knowledge base."
            )

        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history[-6:])  # last few turns for conversation memory
        messages.append({"role": "user", "content": query})
        return messages

    def generate(self, query: str, session_id: str, top_k: int = 4) -> dict:
        if not self.groq_client:
            raise RuntimeError("GROQ_API_KEY is not set on the server.")

        history = self.sessions.setdefault(session_id, [])
        contexts = self.retrieve(query, top_k=top_k)
        messages = self._build_prompt(query, contexts, history)

        completion = self.groq_client.chat.completions.create(
            model=GROQ_MODEL_NAME,
            messages=messages,
            temperature=0.3,
            max_tokens=1024,
        )
        answer = completion.choices[0].message.content

        history.append({"role": "user", "content": query})
        history.append({"role": "assistant", "content": answer})

        return {"answer": answer, "sources": contexts}

    def generate_stream(self, query: str, session_id: str, top_k: int = 4):
        """Yields (event_type, data) tuples for streaming responses."""
        if not self.groq_client:
            raise RuntimeError("GROQ_API_KEY is not set on the server.")

        history = self.sessions.setdefault(session_id, [])
        contexts = self.retrieve(query, top_k=top_k)
        messages = self._build_prompt(query, contexts, history)

        yield ("sources", contexts)

        stream = self.groq_client.chat.completions.create(
            model=GROQ_MODEL_NAME,
            messages=messages,
            temperature=0.3,
            max_tokens=1024,
            stream=True,
        )

        full_answer = ""
        for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                full_answer += delta
                yield ("token", delta)

        history.append({"role": "user", "content": query})
        history.append({"role": "assistant", "content": full_answer})
        yield ("done", None)

    def clear_session(self, session_id: str):
        self.sessions.pop(session_id, None)


# Singleton instance used by the FastAPI app
engine: Optional[RAGEngine] = None


def get_engine() -> RAGEngine:
    global engine
    if engine is None:
        engine = RAGEngine()
    return engine

import uuid
from typing import Callable

import chromadb
from chromadb.errors import NotFoundError as ChromaNotFoundError


class KnowledgeMemoryService:
    """Long-term knowledge memory backed by a separate Chroma collection.

    Stores cross-chunk reasoning results so similar future questions
    can reuse prior answers. Cascade-deletes memories when their
    source chunks are re-indexed.
    """

    COLLECTION_NAME = "knowflow_knowledge_memory"

    def __init__(
        self,
        persist_dir: str,
        embed_fn: Callable[[list[str]], list[list[float]]],
        similarity_threshold: float = 0.85,
    ) -> None:
        self._client = chromadb.PersistentClient(path=persist_dir)
        self._embed_fn = embed_fn
        self._similarity_threshold = similarity_threshold
        self._collection = self._get_or_create_collection()

    def close(self) -> None:
        """Release Chroma resources held by the persistent client."""
        self._client.close()

    def _get_or_create_collection(self):
        try:
            return self._client.get_collection(self.COLLECTION_NAME)
        except ChromaNotFoundError:
            return self._client.create_collection(
                self.COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )

    def store(
        self,
        question: str,
        answerable: str,
        unanswerable: str | None,
        sources: list[str],
        chunk_ids: list[str],
    ) -> str:
        """Store a knowledge memory entry. Returns the memory id."""
        memory_id = str(uuid.uuid4())
        embedding = self._embed_fn([question])[0]

        self._collection.add(
            ids=[memory_id],
            embeddings=[embedding],
            documents=[question],
            metadatas=[
                {
                    "answerable": answerable,
                    "unanswerable": unanswerable or "",
                    "sources": "|||".join(sources),
                    "chunk_ids": "|||".join(chunk_ids),
                }
            ],
        )
        return memory_id

    def query(self, question: str, top_k: int = 3) -> list[dict]:
        """Query for similar knowledge memories.

        Returns memories above the similarity threshold, sorted by similarity desc.
        Each dict has keys: question, answerable, unanswerable, sources, chunk_ids, similarity.
        """
        embedding = self._embed_fn([question])[0]

        results = self._collection.query(
            query_embeddings=[embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )

        memories: list[dict] = []
        if not results["ids"] or not results["ids"][0]:
            return memories

        for i, memory_id in enumerate(results["ids"][0]):
            distance = results["distances"][0][i]
            similarity = 1.0 - distance  # Chroma uses cosine distance

            if similarity < self._similarity_threshold:
                continue

            metadata = results["metadatas"][0][i]
            document = results["documents"][0][i]

            sources_raw = metadata.get("sources", "")
            chunk_ids_raw = metadata.get("chunk_ids", "")

            memories.append(
                {
                    "id": memory_id,
                    "question": document,
                    "answerable": metadata.get("answerable", ""),
                    "unanswerable": metadata.get("unanswerable") or None,
                    "sources": (
                        sources_raw.split("|||") if sources_raw else []
                    ),
                    "chunk_ids": (
                        chunk_ids_raw.split("|||") if chunk_ids_raw else []
                    ),
                    "similarity": similarity,
                }
            )

        return memories

    def delete_by_chunk_ids(self, chunk_ids: list[str]) -> int:
        """Delete all memories that reference any of the given chunk_ids.

        Returns the number of memories deleted.
        """
        if not chunk_ids:
            return 0

        # Query all stored memories (Chroma doesn't support array-contains-any filter)
        all_data = self._collection.get(include=["metadatas"])
        if not all_data["ids"]:
            return 0

        ids_to_delete: list[str] = []
        for i, memory_id in enumerate(all_data["ids"]):
            metadata = all_data["metadatas"][i]
            chunk_ids_raw = metadata.get("chunk_ids", "")
            stored_chunk_ids = set(
                chunk_ids_raw.split("|||") if chunk_ids_raw else []
            )
            if stored_chunk_ids & set(chunk_ids):
                ids_to_delete.append(memory_id)

        if ids_to_delete:
            self._collection.delete(ids=ids_to_delete)

        return len(ids_to_delete)

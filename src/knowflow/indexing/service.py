"""Indexing service: orchestrate document ingestion into vector and BM25 stores."""

from __future__ import annotations

import json
import re
from pathlib import Path

import bm25s
from llama_index.core import SimpleDirectoryReader, StorageContext, VectorStoreIndex
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import BaseNode
from llama_index.retrievers.bm25.base import node_to_metadata_dict
from llama_index.vector_stores.chroma import ChromaVectorStore
import chromadb
from chromadb.errors import NotFoundError as ChromaNotFoundError

from knowflow.contracts.retrieval import NodeMetadata
from knowflow.knowledge_base.registry import DocumentRegistry


def _strip_frontmatter(text: str) -> str:
    """Remove the leading YAML frontmatter block (``---...---``) from *text*.

    Only strips the first ``---`` delimited block.  Text without frontmatter
    is returned unchanged.
    """
    return re.sub(r"^---\n.*?\n---\n", "", text, count=1, flags=re.DOTALL)


class MarkdownLoader:
    """Load markdown documents from a knowledge-base root directory."""

    def __init__(self, kb_root: Path) -> None:
        self._kb_root = Path(kb_root)

    def load(self, relative_path: str) -> list:
        full_path = str(self._kb_root / relative_path)
        return SimpleDirectoryReader(input_files=[full_path]).load_data()


class ChromaAdapter:
    """Chroma vector-store adapter wrapping ChromaVectorStore + VectorStoreIndex."""

    def __init__(self, persist_dir: Path, embed_model) -> None:
        self._persist_dir = Path(persist_dir)
        self._persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self._persist_dir))
        self._collection_name = "knowflow_v1"
        self._embed_model = embed_model

    def rebuild(self, nodes: list[BaseNode]) -> None:
        try:
            self._client.delete_collection(self._collection_name)
        except ChromaNotFoundError:
            pass
        collection = self._client.create_collection(self._collection_name)
        vector_store = ChromaVectorStore(chroma_collection=collection)
        storage_context = StorageContext.from_defaults(vector_store=vector_store)
        VectorStoreIndex(
            nodes=nodes,
            storage_context=storage_context,
            embed_model=self._embed_model,
        )

    def add(self, nodes: list[BaseNode]) -> None:
        collection = self._client.get_collection(self._collection_name)
        vector_store = ChromaVectorStore(chroma_collection=collection)
        index = VectorStoreIndex.from_vector_store(
            vector_store, embed_model=self._embed_model
        )
        index.insert_nodes(nodes)

    def delete_by_doc_id(self, doc_id: str) -> None:
        collection = self._client.get_collection(self._collection_name)
        collection.delete(where={"source_doc_id": doc_id})


class BM25Adapter:
    """Sparse BM25 index adapter backed by bm25s."""

    def __init__(self, persist_dir: Path) -> None:
        self._persist_dir = Path(persist_dir)

    def rebuild_and_persist(self, nodes: list[BaseNode]) -> None:
        corpus = [node.get_content() for node in nodes]
        tokens = bm25s.tokenization.tokenize(corpus)
        bm25 = bm25s.BM25()
        bm25.index(tokens)

        index_dir = self._persist_dir / "bm25_index"
        index_dir.mkdir(parents=True, exist_ok=True)
        bm25.save(str(index_dir))

        # Save full node serialization so BM25Retriever can reconstruct
        # NodeWithScore objects (required for metadata filtering).
        # Must include node_id for BM25Retriever.corpus dict lookups.
        # node_to_metadata_dict overwrites doc_id with ref_doc_id
        # (backward compat for other stores), so restore our custom
        # metadata fields at the top level after the call.
        metadata_list: list[dict] = []
        for node in nodes:
            entry = node_to_metadata_dict(node) | {"node_id": node.node_id}
            # Restore app-level metadata that node_to_metadata_dict clobbers.
            for key in node.metadata:
                entry[key] = node.metadata[key]
            metadata_list.append(entry)
        metadata_path = self._persist_dir / "bm25_metadata.json"
        with open(metadata_path, "w", encoding="utf-8") as f:
            json.dump(metadata_list, f, ensure_ascii=False, default=str)


class IndexingService:
    """Orchestrates document ingestion: registry -> load -> parse -> index."""

    def __init__(
        self,
        *,
        registry: DocumentRegistry,
        loader,
        parser: SentenceSplitter,
        vector_store,
        bm25_builder,
    ) -> None:
        self._registry = registry
        self._loader = loader
        self._parser = parser
        self._vector_store = vector_store
        self._bm25_builder = bm25_builder

    # -- public API -----------------------------------------------------------

    def init(self) -> None:
        """Build or rebuild indexes from every document in the registry."""
        nodes = self._build_all_nodes()
        self._vector_store.rebuild(nodes)
        self._bm25_builder.rebuild_and_persist(nodes)

    def add(self, source_path: str) -> None:
        """Index a single document and rebuild BM25 from all documents."""
        nodes = self._build_document_nodes(source_path)
        self._vector_store.add(nodes)
        self._bm25_builder.rebuild_and_persist(self._build_all_nodes())

    def update(self, source_path: str) -> None:
        """Delete old Chroma nodes for the document, re-index, rebuild BM25."""
        doc = self._registry.get(source_path)
        self._vector_store.delete_by_doc_id(doc.doc_id)
        self._vector_store.add(self._build_document_nodes(source_path))
        self._bm25_builder.rebuild_and_persist(self._build_all_nodes())

    def rebuild(self) -> None:
        """Full rebuild (convenience alias)."""
        self.init()

    # -- internal helpers -----------------------------------------------------

    def _build_all_nodes(self) -> list[BaseNode]:
        all_nodes: list[BaseNode] = []
        for doc in sorted(self._registry.list(), key=lambda d: d.source_path):
            all_nodes.extend(self._build_document_nodes(doc.source_path))
        return all_nodes

    def _build_document_nodes(self, source_path: str) -> list[BaseNode]:
        doc = self._registry.get(source_path)
        documents = self._loader.load(source_path)
        nodes = self._parser.get_nodes_from_documents(documents)

        node_metadata = NodeMetadata(
            doc_id=doc.doc_id,
            title=doc.title,
            source_path=doc.source_path,
            status=doc.status,
            doc_type=doc.doc_type,
            version=doc.version,
            updated_at=doc.updated_at,
        )
        metadata_dict = node_metadata.model_dump(mode="json")
        # llama_index ChromaVectorStore reserves the "doc_id" key internally,
        # so we store a parallel "source_doc_id" key for Chroma where-filtering.
        metadata_dict["source_doc_id"] = metadata_dict["doc_id"]

        for node in nodes:
            node.metadata.update(metadata_dict)

        return nodes

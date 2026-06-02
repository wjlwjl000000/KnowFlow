"""Indexing service: orchestrate document ingestion into vector and BM25 stores."""

from __future__ import annotations

import json
import re
from pathlib import Path

import bm25s
from llama_index.core import SimpleDirectoryReader, StorageContext, VectorStoreIndex
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import BaseNode, Document, TextNode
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
    return re.sub(r"^---\r?\n.*?\r?\n---\r?\n", "", text, count=1, flags=re.DOTALL)


def _content_without_heading(text: str) -> str:
    """Return *text* with the first line (heading) removed.

    If the first line is not a markdown heading, return *text* unchanged.
    """
    lines = text.split("\n", 1)
    if lines and re.match(r"^#{1,6}\s", lines[0]):
        return lines[1].lstrip("\n") if len(lines) > 1 else ""
    return text


def _extract_heading(text: str) -> str:
    """Extract the first-line heading text from *text*, stripping ``#`` markers."""
    first_line = text.split("\n", 1)[0].strip()
    if re.match(r"^#{1,6}\s", first_line):
        return re.sub(r"^#{1,6}\s+", "", first_line)
    return ""


def _postprocess_nodes(
    nodes: list[BaseNode],
    *,
    min_chunk_size: int,
    chunk_size: int,
    overlap: int,
    header_path_sep: str,
) -> list[BaseNode]:
    """Post-process nodes from MarkdownNodeParser.

    1. Filter out shell nodes (heading only, no real content)
    2. Merge adjacent undersized nodes
    3. Split oversized nodes with SentenceSplitter
    4. Inject heading breadcrumb into content
    """
    if not nodes:
        return []

    # ---- Step 1: Filter shell nodes ----
    filtered: list[BaseNode] = []
    for node in nodes:
        content = node.get_content()
        body = _content_without_heading(content)
        if len(body.strip()) >= 30:
            filtered.append(node)

    if not filtered:
        return []

    # ---- Step 2: Merge adjacent undersized nodes ----
    merged: list[BaseNode] = []
    buffer_content = ""
    buffer_metadata: dict = {}
    buffer_header_path = ""

    def flush_buffer():
        nonlocal buffer_content, buffer_metadata, buffer_header_path
        if buffer_content.strip():
            new_node = TextNode(text=buffer_content.strip())
            new_node.metadata.update(buffer_metadata)
            if buffer_header_path:
                new_node.metadata["header_path"] = buffer_header_path
            merged.append(new_node)
        buffer_content = ""
        buffer_metadata = {}
        buffer_header_path = ""

    for node in filtered:
        content = node.get_content()
        header_path = node.metadata.get("header_path", "")

        if buffer_content and len(buffer_content) + len(content) <= min_chunk_size:
            # Merge into buffer
            buffer_content += "\n\n" + content
            if header_path and not buffer_header_path:
                buffer_header_path = header_path
        elif len(content) < min_chunk_size:
            # Start or extend buffer
            if buffer_content:
                buffer_content += "\n\n" + content
            else:
                buffer_content = content
                buffer_metadata = dict(node.metadata)
                buffer_header_path = header_path
        else:
            flush_buffer()
            merged.append(node)

    flush_buffer()

    # ---- Step 3: Split oversized nodes ----
    splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
    result: list[BaseNode] = []
    for node in merged:
        if len(node.get_content()) > chunk_size:
            doc = Document(text=node.get_content(), metadata=node.metadata)
            sub_nodes = splitter.get_nodes_from_documents([doc])
            for sn in sub_nodes:
                sn.metadata.update(node.metadata)
            result.extend(sub_nodes)
        else:
            result.append(node)

    # ---- Step 4: Inject breadcrumb ----
    for node in result:
        content = node.get_content()
        # Skip if breadcrumb already injected (idempotency guard)
        if content.startswith("["):
            continue
        heading = _extract_heading(content)
        header_path = node.metadata.get("header_path", "")

        # Build breadcrumb from header_path + current heading
        path_parts: list[str] = []
        if header_path and header_path != "/":
            # header_path looks like "/Parent1/Parent2/"
            path_parts = [p for p in header_path.strip("/").split("/") if p]
        if heading and (not path_parts or heading != path_parts[-1]):
            path_parts.append(heading)

        if path_parts:
            breadcrumb = "[" + header_path_sep.join(path_parts) + "]"
            # Inject breadcrumb at the very beginning of content
            node.set_content(breadcrumb + "\n" + content)

    return result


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
        min_chunk_size: int = 150,
        chunk_size: int = 1024,
        overlap: int = 80,
        header_path_sep: str = " > ",
    ) -> None:
        self._registry = registry
        self._loader = loader
        self._parser = parser
        self._vector_store = vector_store
        self._bm25_builder = bm25_builder
        self._min_chunk_size = min_chunk_size
        self._chunk_size = chunk_size
        self._overlap = overlap
        self._header_path_sep = header_path_sep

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

        # Strip YAML frontmatter before parsing
        for document in documents:
            document.set_content(_strip_frontmatter(document.text))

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

        # Apply post-processing pipeline
        nodes = _postprocess_nodes(
            nodes,
            min_chunk_size=self._min_chunk_size,
            chunk_size=self._chunk_size,
            overlap=self._overlap,
            header_path_sep=self._header_path_sep,
        )

        return nodes

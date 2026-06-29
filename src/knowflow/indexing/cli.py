"""CLI maintenance commands for the KnowFlow knowledge base.

Entry points (defined in pyproject.toml [project.scripts])::

    knowflow-kb init
    knowflow-kb add <markdown_path> --title ... --doc-type ... --version ...
    knowflow-kb update <source_path>
    knowflow-kb rebuild
    knowflow-kb list
    knowflow-kb show <source_path>
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from knowflow.config import load_dotenv_once

load_dotenv_once()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="knowflow-kb",
        description="KnowFlow knowledge base maintenance CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # ------- init -------
    subparsers.add_parser("init", help="Build or rebuild all indexes from the registry.")

    # ------- add -------
    add_parser = subparsers.add_parser("add", help="Register and index a new document.")
    add_parser.add_argument("markdown_path", help="Path to the markdown file.")
    add_parser.add_argument("--title", required=True, help="Document title.")
    add_parser.add_argument("--doc-type", required=True, dest="doc_type",
                            choices=["policy", "process", "faq", "api_reference", "other"],
                            help="Document type.")
    add_parser.add_argument("--version", required=True, help="Document version.")
    add_parser.add_argument("--status", default="active",
                            choices=["active", "inactive"],
                            help="Document status (default: active).")

    # ------- update -------
    update_parser = subparsers.add_parser("update", help="Re-index an existing document.")
    update_parser.add_argument("source_path", help="Source path registered in the registry.")

    # ------- rebuild -------
    subparsers.add_parser("rebuild", help="Full rebuild (alias for init).")

    # ------- list -------
    subparsers.add_parser("list", help="List all registered documents.")

    # ------- show -------
    show_parser = subparsers.add_parser("show", help="Show details for one document.")
    show_parser.add_argument("source_path", help="Source path to look up.")

    # ------- config (shared) -------
    parser.add_argument("--config", default="configs/config.yaml",
                        help="Path to runtime config (default: configs/config.yaml).")

    args = parser.parse_args(argv)

    try:
        _dispatch(args)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


def _dispatch(args: argparse.Namespace) -> None:
    config_path = Path(args.config)

    if args.command == "init":
        _cmd_init(config_path)
    elif args.command == "add":
        _cmd_add(config_path, args.markdown_path, args.title,
                 args.doc_type, args.version, args.status)
    elif args.command == "update":
        _cmd_update(config_path, args.source_path)
    elif args.command == "rebuild":
        _cmd_rebuild(config_path)
    elif args.command == "list":
        _cmd_list(config_path)
    elif args.command == "show":
        _cmd_show(config_path, args.source_path)


# ---------------------------------------------------------------------------
# Command implementations
# ---------------------------------------------------------------------------


def _load_service(config_path: Path):
    """Bootstrap the IndexingService from a runtime config file."""
    from knowflow.config import load_runtime_config
    from knowflow.knowledge_base.registry import DocumentRegistry
    from knowflow.indexing.service import (
        BM25Adapter,
        ChromaAdapter,
        IndexingService,
        MarkdownLoader,
    )

    cfg = load_runtime_config(config_path)
    kb_root = Path(cfg.knowledge_base.root)

    registry_path = kb_root / cfg.knowledge_base.registry
    registry = DocumentRegistry.load(registry_path)

    loader = MarkdownLoader(kb_root=kb_root)

    if cfg.parser.type == "markdown":
        from llama_index.core.node_parser import MarkdownNodeParser
        parser = MarkdownNodeParser(
            header_path_separator="/",
        )
    else:
        from llama_index.core.node_parser import SentenceSplitter
        parser = SentenceSplitter(
            chunk_size=cfg.parser.chunk_size,
            chunk_overlap=cfg.parser.overlap,
        )

    persist_dir = kb_root / ".index"
    persist_dir.mkdir(parents=True, exist_ok=True)

    if cfg.embedding.provider == "local":
        from knowflow.indexing.local_embedding import LocalONNXEmbedding

        embed_model = LocalONNXEmbedding(
            cfg.embedding.model,
            embed_batch_size=getattr(cfg.embedding, "batch_size", 32),
        )
    else:
        from knowflow.config import resolve_embedding_env
        from llama_index.embeddings.openai import OpenAIEmbedding

        api_key, base_url = resolve_embedding_env(cfg.embedding)
        embed_kwargs: dict[str, str] = {}
        if api_key:
            embed_kwargs["api_key"] = api_key
        if base_url:
            embed_kwargs["api_base"] = base_url
        # OpenAIEmbedding validates model against a fixed enum. For non-OpenAI
        # providers, pass a valid OpenAI model name then override via model_name.
        if cfg.embedding.provider != "openai":
            embed_kwargs["model_name"] = cfg.embedding.model
            model = "text-embedding-3-small"
        else:
            model = cfg.embedding.model
        embed_model = OpenAIEmbedding(model=model, embed_batch_size=64, **embed_kwargs)

    vector_adapter = ChromaAdapter(persist_dir / "chroma", embed_model)
    bm25_adapter = BM25Adapter(persist_dir / "bm25")

    service = IndexingService(
        registry=registry,
        loader=loader,
        parser=parser,
        vector_store=vector_adapter,
        bm25_builder=bm25_adapter,
        chunk_size=cfg.parser.chunk_size,
        overlap=cfg.parser.overlap,
        header_path_sep=cfg.parser.header_path_separator,
    )
    return service, cfg, kb_root


def _load_registry(config_path: Path):
    """Load config and registry only (no indexing service)."""
    from knowflow.config import load_runtime_config
    from knowflow.knowledge_base.registry import DocumentRegistry

    cfg = load_runtime_config(config_path)
    kb_root = Path(cfg.knowledge_base.root)
    registry_path = kb_root / cfg.knowledge_base.registry
    registry = DocumentRegistry.load(registry_path)
    return registry, cfg, kb_root


def _cmd_init(config_path: Path) -> None:
    service, _, _ = _load_service(config_path)
    service.init()
    print("Indexes built successfully.")


def _cmd_add(
    config_path: Path,
    markdown_path: str,
    title: str,
    doc_type: str,
    version: str,
    status: str,
) -> None:
    registry, _, kb_root = _load_registry(config_path)

    relative_path = str(Path(markdown_path).relative_to(kb_root))
    doc = registry.add(
        relative_path,
        title=title,
        status=status,
        doc_type=doc_type,
        version=version,
        updated_at=date.today(),
    )

    service, _, _ = _load_service(config_path)
    service.add(relative_path)
    print(f"Document added: {doc.doc_id} -> {relative_path}")


def _cmd_update(config_path: Path, source_path: str) -> None:
    service, _, _ = _load_service(config_path)
    service.update(source_path)
    print(f"Document re-indexed: {source_path}")


def _cmd_rebuild(config_path: Path) -> None:
    _cmd_init(config_path)


def _cmd_list(config_path: Path) -> None:
    registry, _, _ = _load_registry(config_path)

    for doc in sorted(registry.list(), key=lambda d: d.source_path):
        print(f"{doc.doc_id:12s} {doc.status:8s} {doc.doc_type:15s} "
              f"{doc.version:6s} {doc.source_path}")


def _cmd_show(config_path: Path, source_path: str) -> None:
    registry, _, _ = _load_registry(config_path)

    doc = registry.get(source_path)
    print(f"doc_id:      {doc.doc_id}")
    print(f"title:       {doc.title}")
    print(f"source_path: {doc.source_path}")
    print(f"status:      {doc.status}")
    print(f"doc_type:    {doc.doc_type}")
    print(f"version:     {doc.version}")
    print(f"updated_at:  {doc.updated_at}")


if __name__ == "__main__":
    main()

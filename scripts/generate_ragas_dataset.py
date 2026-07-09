import argparse
import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path

# Workaround for OMP: Error #15 on Windows — libiomp5md.dll conflict between
# PyTorch and scikit-learn / other OpenMP-linked libraries loaded by ragas.
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

# Avoid import-time network calls to HuggingFace Hub (common issue in China).
# Set these before any library that may pull from HF at import time (datasets,
# transformers, sentence-transformers, ragas, etc.).
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
# Fallback: use HF mirror if the library rejects offline mode entirely.
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from dotenv import load_dotenv

import knowflow._compat  # noqa: F401  isort: skip


@dataclass(frozen=True)
class ModelConfig:
    model: str
    api_key: str
    base_url: str | None


def log_progress(message: str) -> None:
    print(f"[generate_ragas_dataset] {message}", flush=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Use Ragas to generate a local RAG test dataset from Markdown documents."
    )
    parser.add_argument(
        "--raw-kg-output",
        default="storage/ragas/knowledge_graph_raw.json",
        help="JSON path for the raw Ragas knowledge graph before transforms.",
    )
    parser.add_argument(
        "--docs-dir",
        default="knowledge_base/documents",
        help="Directory containing source Markdown documents.",
    )
    parser.add_argument(
        "--output",
        default="knowledge_base/ragas_datasets_mvp.csv",
        help="CSV path for the generated test dataset.",
    )
    parser.add_argument(
        "--kg-output",
        default="storage/ragas/knowledge_graph.json",
        help="JSON path for the generated Ragas knowledge graph.",
    )
    parser.add_argument(
        "--testset-size",
        type=int,
        default=80,
        help="Number of test samples to generate.",
    )
    parser.add_argument(
        "--query-mode",
        choices=("mixed", "multi-hop-specific"),
        default="mixed",
        help=(
            "Query synthesis mode. 'mixed' keeps the existing single/multi-hop "
            "distribution. 'multi-hop-specific' generates only multi-hop "
            "specific samples using theme-overlap relationships."
        ),
    )
    parser.add_argument(
        "--multi-hop-min-contexts",
        type=int,
        default=2,
        help="Minimum number of reference contexts for multi-hop-specific generation.",
    )
    parser.add_argument(
        "--multi-hop-max-contexts",
        type=int,
        default=5,
        help="Maximum number of reference contexts for multi-hop-specific generation.",
    )
    parser.add_argument(
        "--llm-env-prefix",
        default="DEEPSEEK",
        help="Environment prefix for the generator LLM: <PREFIX>_MODEL/API_KEY/BASE_URL.",
    )
    parser.add_argument(
        "--embeddings-env-prefix",
        default="EMBEDDINGS",
        help="Environment prefix for embeddings: <PREFIX>_MODEL/API_KEY/BASE_URL.",
    )
    parser.add_argument(
        "--llm-model-env",
        default="DEEPSEEK_FLASH_MODEL",
        help="Environment variable name for the LLM model.",
    )
    parser.add_argument(
        "--llm-api-key-env",
        default="DEEPSEEK_API_KEY",
        help="Environment variable name for the LLM API key.",
    )
    parser.add_argument(
        "--llm-base-url-env",
        default="DEEPSEEK_BASE_URL",
        help="Environment variable name for the LLM base URL.",
    )
    parser.add_argument(
        "--embeddings-model-env",
        default="ZHIPUAI_EMBEDDINGS_MODEL",
        help="Environment variable name for the embeddings model.",
    )
    parser.add_argument(
        "--embeddings-api-key-env",
        default="ZHIPUAI_EMBEDDINGS_API_KEY",
        help="Environment variable name for the embeddings API key.",
    )
    parser.add_argument(
        "--embeddings-base-url-env",
        default="ZHIPUAI_EMBEDDINGS_BASE_URL",
        help="Environment variable name for the embeddings base URL.",
    )
    return parser.parse_args(argv)


def v1_persona_specs() -> list[dict[str, str]]:
    language_rule = "必须使用简体中文提出问题，不得使用英文提问，不得中英混杂；API、RAG、IT、HR 等通用缩写可以保留。"
    scenario_rule = (
        "问题必须像真实工作场景中的员工请求，使用第一人称或明确业务角色，"
        "包含具体任务、限制条件、突发情况或业务目的。不要生成考试式问题，"
        "不要写成“根据某制度请问”这类为了提问而提问的表述，"
        "也不要为了形成多跳而引入用户没有表达的审批、权限或风险诉求。"
    )
    return [
        {
            "name": "Employee",
            "role_description": f"从个人工作需要出发，询问员工手册、请假考勤、报销、差旅和常见内部服务问题。{language_rule}{scenario_rule}",
        },
        {
            "name": "Team Lead",
            "role_description": f"从团队管理和流程协调视角提问，关注成员请假、差旅安排、工单协作和制度执行细节。{language_rule}{scenario_rule}",
        },
        {
            "name": "HR Specialist",
            "role_description": f"从人力资源支持视角提问，关注员工手册、考勤假期、入离职支持和员工服务 FAQ。{language_rule}{scenario_rule}",
        },
        {
            "name": "Finance Specialist",
            "role_description": f"从费用审核和流程支持视角提问，关注报销材料、费用标准、审批节点和差旅报销说明。{language_rule}{scenario_rule}",
        },
        {
            "name": "IT Support Engineer",
            "role_description": f"从内部技术支持视角提问，关注 IT 工单、账号设备、内部工具使用和服务流程。{language_rule}{scenario_rule}",
        },
        {
            "name": "Information Security Specialist",
            "role_description": f"从安全合规支持视角提问，关注信息安全政策、账号使用、数据处理规范和安全操作要求。{language_rule}{scenario_rule}",
        },
        {
            "name": "Internal Developer",
            "role_description": f"从内部系统集成视角提问，关注内部 API、工具文档、调用流程和技术说明。{language_rule}{scenario_rule}",
        },
    ]


def v1_query_distribution_weights(query_mode: str = "mixed") -> dict[str, float]:
    if query_mode == "mixed":
        return {
            "SingleHopSpecificQuerySynthesizer": 0.75,
            "MultiHopSpecificQuerySynthesizer": 0.25,
            # "MultiHopAbstractQuerySynthesizer": 0.00,  # 待文档丰富后调回 0.07
        }
    if query_mode == "multi-hop-specific":
        return {
            "MultiHopSpecificQuerySynthesizer": 1.0,
        }
    raise ValueError(f"Unsupported query mode: {query_mode}")


def model_config_from_env(prefix: str) -> ModelConfig:
    return model_config_from_env_names(
        model_env=f"{prefix}_MODEL",
        api_key_env=f"{prefix}_API_KEY",
        base_url_env=f"{prefix}_BASE_URL",
    )


def model_config_from_env_names(model_env: str, api_key_env: str, base_url_env: str | None) -> ModelConfig:
    model = os.getenv(model_env)
    api_key = os.getenv(api_key_env)
    base_url = os.getenv(base_url_env) if base_url_env else None

    missing = [
        name
        for name, value in (
            (model_env, model),
            (api_key_env, api_key),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")

    return ModelConfig(model=model, api_key=api_key, base_url=base_url)


def resolve_model_config(prefix: str, model_env: str | None, api_key_env: str | None, base_url_env: str | None):
    return model_config_from_env_names(
        model_env=model_env or f"{prefix}_MODEL",
        api_key_env=api_key_env or f"{prefix}_API_KEY",
        base_url_env=base_url_env or f"{prefix}_BASE_URL",
    )


def resolve_ragas_llm(generator, fallback_llm):
    return getattr(generator, "llm", None) or fallback_llm


def load_markdown_documents(docs_dir: str):
    """Load raw Markdown documents as langchain_core Documents."""
    try:
        from langchain_core.documents import Document
    except ImportError as exc:
        raise RuntimeError("Missing dependency: langchain-core") from exc

    root = Path(docs_dir)
    if not root.exists():
        raise FileNotFoundError(f"Documents directory does not exist: {root}")

    documents = []
    for path in sorted(root.rglob("*.md")):
        documents.append(
            Document(
                page_content=path.read_text(encoding="utf-8"),
                metadata={"source": str(path)},
            )
        )

    if not documents:
        raise RuntimeError(f"No Markdown documents found in: {root}")

    return documents


# ---------------------------------------------------------------------------
# Production chunking strategy (mirrors IndexingService._build_document_nodes
# + _postprocess_nodes from src/knowflow/indexing/service.py)
# ---------------------------------------------------------------------------

# Same regexes as production
_YAML_FRONTMATTER_RE = re.compile(r"^---\r?\n.*?\r?\n---\r?\n", re.DOTALL)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HEADING_RE = re.compile(r"^#{1,6}\s")


def _strip_frontmatter(text: str) -> str:
    """Remove the leading YAML frontmatter block (``---...---``)."""
    return _YAML_FRONTMATTER_RE.sub("", text, count=1)


def _strip_html_comments(text: str) -> str:
    """Remove HTML comment blocks (``<!-- ... -->``)."""
    return _HTML_COMMENT_RE.sub("", text).strip()


def _content_without_heading(text: str) -> str:
    """Return *text* with the first line (heading) removed."""
    lines = text.split("\n", 1)
    if lines and _HEADING_RE.match(lines[0]):
        return lines[1].lstrip("\n") if len(lines) > 1 else ""
    return text


def _extract_heading(text: str) -> str:
    """Extract the first-line heading text from *text*, stripping ``#`` markers."""
    first_line = text.split("\n", 1)[0].strip()
    if _HEADING_RE.match(first_line):
        return re.sub(r"^#{1,6}\s+", "", first_line)
    return ""


def chunk_documents_with_production_strategy(
    documents: list,
    *,
    chunk_size: int = 1024,
    overlap: int = 80,
    header_path_sep: str = " > ",
) -> list:
    """
    Chunk documents using the exact same pipeline as the production indexing service:

    1. Strip YAML frontmatter + HTML comments
    2. ``MarkdownNodeParser`` splits by heading structure (#, ##, ###)
    3. Filter shell nodes (body content < 30 chars after removing heading)
    4. Split oversized nodes (len > chunk_size) with ``SentenceSplitter``
    5. Compute header_path breadcrumb metadata

    Returns a flat list of ``langchain_core.documents.Document``, each
    representing one production chunk.
    """
    try:
        from langchain_core.documents import Document as LCDocument
        from llama_index.core.node_parser import MarkdownNodeParser, SentenceSplitter
    except ImportError as exc:
        raise RuntimeError(f"Missing dependency for production chunking: {exc}") from exc

    # --- Step 0: Clean document text (same as production) ---
    for doc in documents:
        cleaned = _strip_html_comments(_strip_frontmatter(doc.page_content))
        doc.page_content = cleaned

    # --- Step 1: MarkdownNodeParser (header_path_separator="/" as in CLI) ---
    # Convert langchain Documents → llama_index Documents
    from llama_index.core.schema import Document as LIDocument
    li_docs = [
        LIDocument(text=doc.page_content, metadata=dict(doc.metadata))
        for doc in documents
        if doc.page_content.strip()
    ]
    if not li_docs:
        return []

    md_parser = MarkdownNodeParser(header_path_separator="/")
    nodes = md_parser.get_nodes_from_documents(li_docs)

    # --- Step 2: Post-process identical to _postprocess_nodes ---
    # 2a. Filter shell nodes (body < 30 chars)
    filtered: list = []
    for node in nodes:
        body = _content_without_heading(node.get_content())
        if len(body.strip()) >= 30:
            filtered.append(node)

    if not filtered:
        return []

    # 2b. Split oversized nodes
    splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=overlap)
    result: list = []
    for node in filtered:
        if len(node.get_content()) > chunk_size:
            sub_doc = LIDocument(text=node.get_content(), metadata=node.metadata)
            sub_nodes = splitter.get_nodes_from_documents([sub_doc])
            for sn in sub_nodes:
                sn.metadata.update(node.metadata)
            result.extend(sub_nodes)
        else:
            result.append(node)

    # 2c. Compute header_path breadcrumb
    for node in result:
        content = node.get_content()
        heading = _extract_heading(content)
        raw_header_path = node.metadata.get("header_path", "")

        path_parts: list[str] = []
        if raw_header_path and raw_header_path != "/":
            path_parts = [p for p in raw_header_path.strip("/").split("/") if p]
        if heading and (not path_parts or heading != path_parts[-1]):
            path_parts.append(heading)

        node.metadata["header_path"] = (
            header_path_sep.join(path_parts) if path_parts else ""
        )

    # --- Step 3: Convert back to langchain Documents ---
    chunk_docs = []
    for node in result:
        chunk_docs.append(
            LCDocument(
                page_content=node.get_content(),
                metadata=dict(node.metadata),
            )
        )

    return chunk_docs


def test_category_from_synthesizer(synthesizer_name: str) -> str:
    normalized = synthesizer_name.lower()
    if "single_hop" in normalized:
        return "single_hop"
    if "multi_hop" in normalized:
        return "multi_hop"
    return "unknown"


def add_dataset_metadata(df, source: str = "ragas_auto"):
    enriched = df.copy()
    enriched["test_category"] = enriched["synthesizer_name"].map(test_category_from_synthesizer)
    enriched["source"] = source
    return enriched


def theme_overlap_items_to_combinations(overlapped_items) -> list[list[str]]:
    if isinstance(overlapped_items, dict):
        raw_items = list(overlapped_items.keys())
    elif isinstance(overlapped_items, list):
        raw_items = overlapped_items
    else:
        return []

    combinations: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for item in raw_items:
        if isinstance(item, str):
            values = [item]
        elif isinstance(item, (list, tuple)):
            values = [value for value in item if isinstance(value, str)]
        else:
            continue

        deduped = []
        for value in values:
            value = value.strip()
            if value and value not in deduped:
                deduped.append(value)

        if not deduped:
            continue

        key = tuple(value.lower() for value in deduped)
        if key in seen:
            continue
        seen.add(key)
        combinations.append(deduped)

    return combinations


def validate_multi_hop_context_range(min_contexts: int, max_contexts: int) -> None:
    if min_contexts < 2:
        raise ValueError("--multi-hop-min-contexts must be at least 2")
    if max_contexts < min_contexts:
        raise ValueError("--multi-hop-max-contexts must be greater than or equal to --multi-hop-min-contexts")


def variable_hop_target_count(index: int, *, min_contexts: int, max_contexts: int) -> int:
    validate_multi_hop_context_range(min_contexts, max_contexts)
    span = max_contexts - min_contexts + 1
    return min_contexts + (index % span)


def _node_sort_key(node) -> str:
    return str(getattr(node, "id", node))


def _extend_unique(values: list[str], additions) -> None:
    for value in additions:
        if value and value not in values:
            values.append(value)


def build_theme_overlap_adjacency(relationships, *, relation_type: str, relation_overlap_property: str) -> dict:
    adjacency: dict = {}
    for relationship in relationships:
        if relationship.type != relation_type:
            continue

        combinations = theme_overlap_items_to_combinations(
            relationship.properties.get(relation_overlap_property, [])
        )
        themes = tuple(dict.fromkeys(theme for combo in combinations for theme in combo))
        if not themes:
            continue

        adjacency.setdefault(relationship.source, []).append((relationship.target, themes))
        adjacency.setdefault(relationship.target, []).append((relationship.source, themes))

    for edges in adjacency.values():
        edges.sort(key=lambda edge: _node_sort_key(edge[0]))
    return adjacency


def expand_theme_overlap_nodes(
    *,
    seed_nodes,
    seed_themes,
    adjacency: dict,
    target_contexts: int,
):
    selected = list(seed_nodes)
    selected_set = set(selected)
    themes = list(dict.fromkeys(seed_themes))

    while len(selected) < target_contexts:
        candidates: dict = {}
        for node in selected:
            for neighbor, edge_themes in adjacency.get(node, []):
                if neighbor in selected_set:
                    continue
                candidate = candidates.setdefault(neighbor, [])
                _extend_unique(candidate, edge_themes)

        if not candidates:
            break

        best_neighbor, best_themes = max(
            candidates.items(),
            key=lambda item: (len(item[1]), -len(_node_sort_key(item[0])), _node_sort_key(item[0])),
        )
        selected.append(best_neighbor)
        selected_set.add(best_neighbor)
        _extend_unique(themes, best_themes)

    return selected, themes


def prepare_v1_dataset(df):
    prepared = df.copy()
    for column in ("persona_name", "query_style", "query_length"):
        if column in prepared.columns:
            prepared[column] = prepared[column].fillna("")

    return add_dataset_metadata(prepared)


async def _adapt_query_distribution_prompts(query_distribution, llm, language: str):
    for synthesizer, _weight in query_distribution:
        prompts = await synthesizer.adapt_prompts(language, llm=llm)
        synthesizer.set_prompts(**prompts)


def adapt_query_distribution_prompts(query_distribution, llm, language: str = "chinese"):
    log_progress(f"adapting Ragas synthesizer prompts to {language}")
    try:
        asyncio.run(_adapt_query_distribution_prompts(query_distribution, llm=llm, language=language))
        log_progress(f"adapted Ragas synthesizer prompts to {language}")
    except Exception as exc:
        log_progress(f"WARNING: prompt adaptation failed ({exc}). "
                      f"Prompts will remain in English; personas still enforce Chinese output.")
    return query_distribution


def import_generation_dependencies():
    # CRITICAL: ragas must be imported BEFORE langchain_openai.
    # In the conda `langchain` environment, importing langchain_openai first
    # (which pulls in tiktoken's native Rust extension) then importing ragas
    # (which pulls in PyTorch) causes a Windows DLL conflict → exit code 5
    # (ERROR_ACCESS_DENIED).  Reversing the order avoids the conflict entirely.

    # Phase 1: import ragas and its submodules first.
    log_progress("importing ragas (top-level)")
    try:
        import ragas  # noqa: F811
    except BaseException as exc:
        log_progress(f"failed while importing ragas: {exc!r}")
        raise
    log_progress("imported ragas (top-level)")

    log_progress("importing ragas.testset")
    try:
        import ragas.testset  # noqa: F401
    except BaseException as exc:
        log_progress(f"failed while importing ragas.testset: {exc!r}")
        raise
    log_progress("imported ragas.testset")

    log_progress("importing ragas.testset.TestsetGenerator")
    try:
        from ragas.testset import TestsetGenerator
    except BaseException as exc:
        log_progress(f"failed while importing ragas.testset.TestsetGenerator: {exc!r}")
        log_progress("ragas.testset.TestsetGenerator unavailable; trying ragas.testset.synthesizers.generate")
        try:
            from ragas.testset.synthesizers.generate import TestsetGenerator
        except BaseException as fallback_exc:
            log_progress(
                "failed while importing ragas.testset.synthesizers.generate.TestsetGenerator: "
                f"{fallback_exc!r}"
            )
            raise RuntimeError(
                "Failed to import TestsetGenerator from known Ragas paths. Check the installed ragas version."
            ) from fallback_exc

        log_progress("imported ragas.testset.synthesizers.generate.TestsetGenerator")
    else:
        log_progress("imported ragas.testset.TestsetGenerator")

    # Phase 2: import langchain_openai after ragas is fully loaded.
    log_progress("importing langchain_openai")
    try:
        from langchain_openai import ChatOpenAI, OpenAIEmbeddings
    except BaseException as exc:
        log_progress(f"failed while importing langchain_openai: {exc!r}")
        raise RuntimeError(
            "Failed to import langchain_openai. Check the installed langchain-openai package and its dependencies."
        ) from exc
    log_progress("imported langchain_openai")

    return ChatOpenAI, OpenAIEmbeddings, TestsetGenerator


def create_v1_personas():
    try:
        from ragas.testset.persona import Persona
    except ImportError as exc:
        raise RuntimeError("Missing dependency: ragas") from exc

    return [Persona(**spec) for spec in v1_persona_specs()]


def create_v1_query_distribution(
    llm,
    query_mode: str = "mixed",
    *,
    multi_hop_min_contexts: int = 2,
    multi_hop_max_contexts: int = 5,
):
    try:
        from ragas.testset.synthesizers import (
            MultiHopAbstractQuerySynthesizer,
            MultiHopSpecificQuerySynthesizer,
            SingleHopSpecificQuerySynthesizer,
        )
        from ragas.testset.synthesizers.base import QueryStyle
        from ragas.testset.synthesizers.prompts import ThemesPersonasInput
    except ImportError as exc:
        raise RuntimeError("Missing dependency: ragas") from exc

    # SingleHopSpecificQuerySynthesizer 默认使用 property_name="entities"，
    # 但 NERExtractor 对流程/规则类文本提取率低（~55% 节点命中）。
    # ThemesExtractor 覆盖 100% 节点，改为使用 themes 作为 single_hop 的
    # scenario 生成依据，避免因 entity 缺失导致 scenario 数量不足。
    from dataclasses import dataclass

    @dataclass
    class ThemesSingleHopSynthesizer(SingleHopSpecificQuerySynthesizer):
        property_name: str = "themes"

    class ThemePairMultiHopSpecificSynthesizer(MultiHopSpecificQuerySynthesizer):
        def __init__(self, *args, min_contexts: int = 2, max_contexts: int = 5, **kwargs):
            super().__init__(*args, **kwargs)
            validate_multi_hop_context_range(min_contexts, max_contexts)
            self.min_contexts = min_contexts
            self.max_contexts = max_contexts
            if not getattr(self, "llm_context", None):
                self.llm_context = (
                    "Generate the query and reference answer so every provided "
                    "`<n-hop>` context contributes at least one explicit fact. "
                    "Do not introduce approval, permission, or risk requirements "
                    "unless they are directly supported by the provided contexts."
                )
            if hasattr(self, "kwargs"):
                self.kwargs["min_contexts"] = min_contexts
                self.kwargs["max_contexts"] = max_contexts

        async def _generate_scenarios(
            self,
            n: int,
            knowledge_graph,
            persona_list,
            callbacks,
        ):
            triplets = self.get_node_clusters(knowledge_graph)
            if len(triplets) == 0:
                raise ValueError(
                    "No clusters found in the knowledge graph. Try changing the relationship condition."
                )

            adjacency = build_theme_overlap_adjacency(
                knowledge_graph.relationships,
                relation_type=self.relation_type,
                relation_overlap_property=self.relation_overlap_property,
            )

            scenarios = []
            max_attempts = max(len(triplets), n * len(triplets))
            for attempt in range(max_attempts):
                if len(scenarios) >= n:
                    break

                triplet = triplets[attempt % len(triplets)]
                node_a, node_b = triplet[0], triplet[-1]
                overlapped_items = triplet[1].properties[self.relation_overlap_property]
                combinations = theme_overlap_items_to_combinations(overlapped_items)
                if not combinations:
                    continue

                seed_themes = tuple(dict.fromkeys(theme for combo in combinations for theme in combo))
                target_contexts = variable_hop_target_count(
                    len(scenarios),
                    min_contexts=self.min_contexts,
                    max_contexts=self.max_contexts,
                )
                nodes, themes = expand_theme_overlap_nodes(
                    seed_nodes=(node_a, node_b),
                    seed_themes=seed_themes,
                    adjacency=adjacency,
                    target_contexts=target_contexts,
                )
                if len(nodes) != target_contexts:
                    continue

                prompt_input = ThemesPersonasInput(themes=themes, personas=persona_list)
                persona_concepts = await self.theme_persona_matching_prompt.generate(
                    data=prompt_input,
                    llm=self.llm,
                    callbacks=callbacks,
                )

                base_scenarios = self.prepare_combinations(
                    nodes,
                    [themes],
                    personas=persona_list,
                    persona_item_mapping=persona_concepts.mapping,
                    property_name=self.property_name,
                )
                if not base_scenarios:
                    continue

                base_scenarios = self.sample_diverse_combinations(
                    base_scenarios,
                    1,
                )
                scenarios.extend(base_scenarios)

            if len(scenarios) < n:
                raise ValueError(
                    f"Only generated {len(scenarios)} variable-hop scenarios out of {n}. "
                    "Try lowering --multi-hop-max-contexts or improving theme overlap density."
                )

            return scenarios

        def prepare_combinations(self, *args, **kwargs):
            possible_combinations = super().prepare_combinations(*args, **kwargs)
            constrained = []
            for entry in possible_combinations:
                if len(entry.get("nodes", [])) < 2:
                    continue
                entry["styles"] = [QueryStyle.PERFECT_GRAMMAR]
                constrained.append(entry)
            return constrained

    if query_mode == "mixed":
        # MultiHopAbstractQuerySynthesizer 依赖知识图谱中存在足够的间接关系簇（indirect clusters）。
        # 当 documents 数量少、文档间交叉引用不丰富时，ragas 会抛 ValueError:
        #   "No relationships match the provided condition. Cannot form clusters."
        # 可将其权重调为 0.0 以跳过该合成器，同时保留代码结构便于后续恢复。
        query_distribution = [
            (ThemesSingleHopSynthesizer(llm=llm), 0.75),
            (MultiHopSpecificQuerySynthesizer(llm=llm), 0.25),
            # (MultiHopAbstractQuerySynthesizer(llm=llm), 0.00),  # 待文档丰富后调回 0.07
        ]
    elif query_mode == "multi-hop-specific":
        query_distribution = [
            (
                ThemePairMultiHopSpecificSynthesizer(
                    llm=llm,
                    property_name="themes",
                    relation_type="themes_overlap",
                    relation_overlap_property="overlapped_items",
                    min_contexts=multi_hop_min_contexts,
                    max_contexts=multi_hop_max_contexts,
                ),
                1.0,
            )
        ]
    else:
        raise ValueError(f"Unsupported query mode: {query_mode}")
    return adapt_query_distribution_prompts(query_distribution, llm=llm, language="simplified chinese")


def create_relationship_builders(CosineSimilarityBuilder, OverlapScoreBuilder, filter_nodes=None) -> list:
    return [
        CosineSimilarityBuilder(
            property_name="summary_embedding",
            new_property_name="summary_similarity",
            threshold=0.7,
            filter_nodes=filter_nodes,
        ),
        OverlapScoreBuilder(
            property_name="entities",
            threshold=0.01,
            filter_nodes=filter_nodes,
        ),
        OverlapScoreBuilder(
            property_name="themes",
            threshold=0.01,
            filter_nodes=filter_nodes,
        ),
    ]


def build_testset(
    docs_dir: str,
    testset_size: int,
    llm_config: ModelConfig,
    embeddings_config: ModelConfig,
    kg_output: str,
    raw_kg_output: str,
    query_mode: str = "mixed",
    multi_hop_min_contexts: int = 2,
    multi_hop_max_contexts: int = 5,
):
    """
    Build a Ragas testset using the PRODUCTION chunking strategy.

    Pipeline:
    1. Load .md documents from *docs_dir*
    2. Initialize LLM + embedding clients
    3. Build KnowledgeGraph with DOCUMENT→CHUNK parent-child topology
       (DOCUMENT nodes = full source files; CHUNK nodes = production chunks)
    4. Apply ``default_transforms_for_prechunked`` (skips Ragas internal splitting)
    5. Generate test samples with personas and query distribution
    """
    ChatOpenAI, OpenAIEmbeddings, TestsetGenerator = import_generation_dependencies()

    # Also import what we need for the pre-chunked KG pipeline
    try:
        from ragas.testset.graph import KnowledgeGraph, Node, NodeType, Relationship
        from ragas.testset.transforms import default_transforms_for_prechunked, apply_transforms
        from ragas.testset.synthesizers.generate import RunConfig
    except ImportError as exc:
        raise RuntimeError(f"Missing ragas submodules: {exc}") from exc

    # ---- Step 1: Load documents ----
    log_progress(f"loading Markdown documents from {docs_dir}")
    documents = load_markdown_documents(docs_dir)
    log_progress(f"loaded {len(documents)} Markdown documents")

    # ---- Step 2: Initialize LLM and embedding clients (before KG building) ----
    log_progress("initializing LLM and embedding clients")
    llm = ChatOpenAI(
        model=llm_config.model,
        api_key=llm_config.api_key,
        base_url=llm_config.base_url,
        temperature=0.6,
        timeout=60,
    )
    embeddings = OpenAIEmbeddings(
        model=embeddings_config.model,
        api_key=embeddings_config.api_key,
        base_url=embeddings_config.base_url,
        chunk_size=32,
    )

    generator = TestsetGenerator.from_langchain(llm=llm, embedding_model=embeddings)
    ragas_llm = resolve_ragas_llm(generator, llm)

    # ---- Step 3: Build KnowledgeGraph matching Ragas internal structure ----
    # Ragas default_transforms creates: DOCUMENT nodes → (HeadlineSplitter) → CHUNK nodes.
    # CustomNodeFilter reads "summary" from the parent DOCUMENT node for each CHUNK.
    # We replicate the same graph topology, substituting our production chunks for
    # Ragas' internal headlines-based chunks.
    log_progress("building KnowledgeGraph with DOCUMENT→CHUNK parent-child relationships")

    all_nodes: list = []
    all_relationships: list = []
    total_chunks = 0

    for doc_i, doc in enumerate(documents):
        full_text = _strip_html_comments(_strip_frontmatter(doc.page_content)).strip()
        if not full_text:
            continue

        # Create DOCUMENT parent node (same as what Ragas would create internally)
        doc_node = Node(
            type=NodeType.DOCUMENT,
            properties={
                "page_content": full_text,
                "document_metadata": dict(doc.metadata),
            },
        )
        all_nodes.append(doc_node)

        # Chunk THIS document with production strategy
        doc_chunks = chunk_documents_with_production_strategy(
            [doc],
            chunk_size=1024,
            overlap=80,
            header_path_sep=" > ",
        )

        # Create CHUNK child nodes linked to this DOCUMENT parent
        chunk_nodes_for_doc = []
        for chunk in doc_chunks:
            if not chunk.page_content or not chunk.page_content.strip():
                continue
            chunk_node = Node(
                type=NodeType.CHUNK,
                properties={
                    "page_content": chunk.page_content,
                    "document_metadata": chunk.metadata,
                },
            )
            all_nodes.append(chunk_node)
            chunk_nodes_for_doc.append(chunk_node)

            # child relationship: DOCUMENT → CHUNK
            all_relationships.append(
                Relationship(type="child", source=doc_node, target=chunk_node)
            )

        # next relationship: sequential ordering within document
        for i in range(len(chunk_nodes_for_doc) - 1):
            all_relationships.append(
                Relationship(
                    type="next",
                    source=chunk_nodes_for_doc[i],
                    target=chunk_nodes_for_doc[i + 1],
                )
            )

        total_chunks += len(chunk_nodes_for_doc)
        doc_title = doc.metadata.get("source", doc_i)
        log_progress(f"  doc[{doc_i}]: '{Path(doc_title).stem}' → {len(chunk_nodes_for_doc)} chunks")

    log_progress(f"built KG with {len(all_nodes)} nodes ({len(documents)} DOCUMENT + {total_chunks} CHUNK) and {len(all_relationships)} relationships")
    knowledge_graph = KnowledgeGraph(nodes=all_nodes, relationships=all_relationships)

    # Save raw KG snapshot
    raw_kg_path = Path(raw_kg_output)
    raw_kg_path.parent.mkdir(parents=True, exist_ok=True)
    knowledge_graph.save(raw_kg_path)
    log_progress(f"saved raw knowledge graph to {raw_kg_path}")

    # ---- Step 5: Apply transforms with correct DOCUMENT/CHUNK topology ----
    # We split into two phases because:
    # 1. SummaryExtractor runs on DOCUMENT nodes → stores summary on DOCUMENT
    # 2. We propagate summary from DOCUMENT → each child CHUNK
    # 3. Remaining transforms (filter, embedding, themes, NER, similarity) run on CHUNKs
    log_progress("applying transforms (custom — SummaryExtractor on DOCUMENT, rest on CHUNK)")
    try:
        from ragas.testset.transforms import (
            SummaryExtractor,
            EmbeddingExtractor,
            CosineSimilarityBuilder,
            OverlapScoreBuilder,
            Parallel,
        )
        from ragas.testset.transforms.extractors.llm_based import (
            ThemesExtractor,
            NERExtractor,
        )
        from ragas.testset.transforms.filters import CustomNodeFilter
    except ImportError as exc:
        raise RuntimeError(f"Missing ragas transform modules: {exc}") from exc

    def _filter_docs(node):
        return node.type == NodeType.DOCUMENT

    def _filter_chunks(node):
        return node.type == NodeType.CHUNK

    # Phase 1: Generate document-level summaries
    apply_transforms(
        knowledge_graph,
        [SummaryExtractor(llm=ragas_llm, filter_nodes=_filter_docs)],
    )
    log_progress("phase 1/2: generated document summaries")

    # Propagate summaries from DOCUMENT parents to CHUNK children.
    # CustomNodeFilter reads summary from parent; EmbeddingExtractor reads
    # from the CHUNK node directly.  Both need it available.
    from ragas.testset.graph_queries import get_parent_nodes

    propagated = 0
    for node in knowledge_graph.nodes:
        if node.type == NodeType.CHUNK:
            parents = get_parent_nodes(node, knowledge_graph)
            if parents and "summary" in parents[0].properties:
                node.properties["summary"] = parents[0].properties["summary"]
                propagated += 1
    log_progress(f"propagated summaries from DOCUMENT → {propagated} CHUNK nodes")

    # Phase 2: Filter, embed, extract themes/entities, build relationships
    transforms_phase2 = [
        CustomNodeFilter(llm=ragas_llm, filter_nodes=_filter_chunks),
        Parallel(
            EmbeddingExtractor(
                embedding_model=generator.embedding_model,
                property_name="summary_embedding",
                embed_property_name="summary",
                filter_nodes=_filter_chunks,
            ),
            ThemesExtractor(llm=ragas_llm, filter_nodes=_filter_chunks),
            NERExtractor(llm=ragas_llm, filter_nodes=_filter_chunks),
        ),
        Parallel(*create_relationship_builders(
            CosineSimilarityBuilder,
            OverlapScoreBuilder,
            filter_nodes=_filter_chunks,
        )),
    ]
    apply_transforms(knowledge_graph, transforms_phase2)
    log_progress("phase 2/2: finished remaining transforms")

    # Save transformed KG
    kg_path = Path(kg_output)
    kg_path.parent.mkdir(parents=True, exist_ok=True)
    knowledge_graph.save(kg_path)
    log_progress(f"saved transformed knowledge graph to {kg_path}")

    # ---- Step 6: Set up personas and query distribution ----
    generator.knowledge_graph = knowledge_graph
    generator.persona_list = create_v1_personas()
    log_progress(f"generating {testset_size} Ragas test samples with {len(generator.persona_list)} personas")

    query_distribution = create_v1_query_distribution(
        generator.llm,
        query_mode=query_mode,
        multi_hop_min_contexts=multi_hop_min_contexts,
        multi_hop_max_contexts=multi_hop_max_contexts,
    )
    # 过滤掉权重 ≤0 的合成器，避免 ragas 内部以 n=0 调用时报错
    # (e.g. MultiHopAbstractQuerySynthesizer → find_n_indirect_clusters(n=0) → ValueError)
    active_distribution = [(syn, w) for syn, w in query_distribution if w > 0]
    if len(active_distribution) < len(query_distribution):
        skipped = len(query_distribution) - len(active_distribution)
        log_progress(f"skipping {skipped} synthesizer(s) with zero weight")

    return generator.generate(
        testset_size=testset_size,
        query_distribution=active_distribution,
        num_personas=len(generator.persona_list),
    )


def main() -> None:
    load_dotenv()
    args = parse_args()

    log_progress("resolving model configuration from environment")
    llm_config = resolve_model_config(
        prefix=args.llm_env_prefix,
        model_env=args.llm_model_env,
        api_key_env=args.llm_api_key_env,
        base_url_env=args.llm_base_url_env,
    )
    embeddings_config = resolve_model_config(
        prefix=args.embeddings_env_prefix,
        model_env=args.embeddings_model_env,
        api_key_env=args.embeddings_api_key_env,
        base_url_env=args.embeddings_base_url_env,
    )
    testset = build_testset(
        docs_dir=args.docs_dir,
        testset_size=args.testset_size,
        llm_config=llm_config,
        embeddings_config=embeddings_config,
        kg_output=args.kg_output,
        raw_kg_output=args.raw_kg_output,
        query_mode=args.query_mode,
        multi_hop_min_contexts=args.multi_hop_min_contexts,
        multi_hop_max_contexts=args.multi_hop_max_contexts,
    )

    log_progress("converting generated testset to CSV")
    df = prepare_v1_dataset(testset.to_pandas())
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True) if output.parent != Path(".") else None
    df.to_csv(output, index=False, encoding="utf-8-sig")
    log_progress(f"generated {len(df)} test samples and saved them to {output}")
    log_progress(f"saved Ragas knowledge graph to {args.kg_output}")
    log_progress(f"query mode: {args.query_mode}")
    if args.query_mode == "multi-hop-specific":
        log_progress(
            f"multi-hop contexts: {args.multi_hop_min_contexts}-{args.multi_hop_max_contexts}"
        )
    log_progress("rows by synthesizer:")
    print(df["synthesizer_name"].value_counts().to_string(), flush=True)
    log_progress("rows by test_category:")
    print(df["test_category"].value_counts().to_string(), flush=True)


if __name__ == "__main__":
    main()

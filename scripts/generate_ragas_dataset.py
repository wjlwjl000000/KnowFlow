import argparse
import asyncio
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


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
        default="knowledge_base/ragas_dataset.csv",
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
        default=50,
        help="Number of test samples to generate.",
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
    return [
        {
            "name": "Employee",
            "role_description": f"从个人工作需要出发，询问员工手册、请假考勤、报销、差旅和常见内部服务问题。{language_rule}",
        },
        {
            "name": "Team Lead",
            "role_description": f"从团队管理和流程协调视角提问，关注成员请假、差旅安排、工单协作和制度执行细节。{language_rule}",
        },
        {
            "name": "HR Specialist",
            "role_description": f"从人力资源支持视角提问，关注员工手册、考勤假期、入离职支持和员工服务 FAQ。{language_rule}",
        },
        {
            "name": "Finance Specialist",
            "role_description": f"从费用审核和流程支持视角提问，关注报销材料、费用标准、审批节点和差旅报销说明。{language_rule}",
        },
        {
            "name": "IT Support Engineer",
            "role_description": f"从内部技术支持视角提问，关注 IT 工单、账号设备、内部工具使用和服务流程。{language_rule}",
        },
        {
            "name": "Information Security Specialist",
            "role_description": f"从安全合规支持视角提问，关注信息安全政策、账号使用、数据处理规范和安全操作要求。{language_rule}",
        },
        {
            "name": "Internal Developer",
            "role_description": f"从内部系统集成视角提问，关注内部 API、工具文档、调用流程和技术说明。{language_rule}",
        },
    ]


def v1_query_distribution_weights() -> dict[str, float]:
    return {
        "SingleHopSpecificQuerySynthesizer": 0.6,
        "MultiHopSpecificQuerySynthesizer": 0.3,
        "MultiHopAbstractQuerySynthesizer": 0.1,
    }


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


def load_markdown_documents(docs_dir: str):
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
    asyncio.run(_adapt_query_distribution_prompts(query_distribution, llm=llm, language=language))
    log_progress(f"adapted Ragas synthesizer prompts to {language}")
    return query_distribution


def import_generation_dependencies():
    log_progress("importing langchain_openai")
    try:
        from langchain_openai import ChatOpenAI, OpenAIEmbeddings
    except BaseException as exc:
        log_progress(f"failed while importing langchain_openai: {exc!r}")
        raise RuntimeError(
            "Failed to import langchain_openai. Check the installed langchain-openai package and its dependencies."
        ) from exc
    log_progress("imported langchain_openai")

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
    return ChatOpenAI, OpenAIEmbeddings, TestsetGenerator


def create_v1_personas():
    try:
        from ragas.testset.persona import Persona
    except ImportError as exc:
        raise RuntimeError("Missing dependency: ragas") from exc

    return [Persona(**spec) for spec in v1_persona_specs()]


def create_v1_query_distribution(llm):
    try:
        from ragas.testset.synthesizers import (
            MultiHopAbstractQuerySynthesizer,
            MultiHopSpecificQuerySynthesizer,
            SingleHopSpecificQuerySynthesizer,
        )
    except ImportError as exc:
        raise RuntimeError("Missing dependency: ragas") from exc

    query_distribution = [
        (SingleHopSpecificQuerySynthesizer(llm=llm), 0.75),
        (MultiHopSpecificQuerySynthesizer(llm=llm), 0.18),
        (MultiHopAbstractQuerySynthesizer(llm=llm), 0.07),
    ]
    return adapt_query_distribution_prompts(query_distribution, llm=llm, language="simplified chinese")


def build_knowledge_graph(documents, llm, embedding_model, raw_kg_output: str):
    try:
        from ragas.testset.graph import KnowledgeGraph, Node, NodeType
        from ragas.testset.transforms import apply_transforms, default_transforms
    except ImportError as exc:
        raise RuntimeError("Missing dependency: ragas") from exc

    nodes = [
        Node(
            type=NodeType.DOCUMENT,
            properties={
                "page_content": document.page_content,
                "document_metadata": document.metadata,
            },
        )
        for document in documents
    ]
    knowledge_graph = KnowledgeGraph(nodes=nodes)
    raw_kg_path = Path(raw_kg_output)
    raw_kg_path.parent.mkdir(parents=True, exist_ok=True)
    knowledge_graph.save(raw_kg_path)
    log_progress(f"saved raw knowledge graph to {raw_kg_path}")

    log_progress("applying Ragas transforms; this can take several minutes")
    transforms = default_transforms(
        documents=list(documents),
        llm=llm,
        embedding_model=embedding_model,
    )
    apply_transforms(knowledge_graph, transforms)
    log_progress("finished applying Ragas transforms")
    return knowledge_graph


def build_testset(
    docs_dir: str,
    testset_size: int,
    llm_config: ModelConfig,
    embeddings_config: ModelConfig,
    kg_output: str,
    raw_kg_output: str,
):
    ChatOpenAI, OpenAIEmbeddings, TestsetGenerator = import_generation_dependencies()

    log_progress(f"loading Markdown documents from {docs_dir}")
    documents = load_markdown_documents(docs_dir)
    log_progress(f"loaded {len(documents)} Markdown documents")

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
    log_progress("building Ragas knowledge graph")
    knowledge_graph = build_knowledge_graph(
        documents=documents,
        llm=generator.llm,
        embedding_model=generator.embedding_model,
        raw_kg_output=raw_kg_output,
    )
    kg_path = Path(kg_output)
    kg_path.parent.mkdir(parents=True, exist_ok=True)
    knowledge_graph.save(kg_path)
    log_progress(f"saved transformed knowledge graph to {kg_path}")

    generator.knowledge_graph = knowledge_graph
    generator.persona_list = create_v1_personas()
    log_progress(f"generating {testset_size} Ragas test samples")
    return generator.generate(
        testset_size=testset_size,
        query_distribution=create_v1_query_distribution(generator.llm),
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
    )

    log_progress("converting generated testset to CSV")
    df = prepare_v1_dataset(testset.to_pandas())
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True) if output.parent != Path(".") else None
    df.to_csv(output, index=False, encoding="utf-8-sig")
    log_progress(f"generated {len(df)} test samples and saved them to {output}")
    log_progress(f"saved Ragas knowledge graph to {args.kg_output}")
    log_progress("rows by synthesizer:")
    print(df["synthesizer_name"].value_counts().to_string(), flush=True)
    log_progress("rows by test_category:")
    print(df["test_category"].value_counts().to_string(), flush=True)


if __name__ == "__main__":
    main()

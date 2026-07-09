import builtins
import importlib.util
import sys
import types
from pathlib import Path

import pandas as pd

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "generate_ragas_dataset.py"
SPEC = importlib.util.spec_from_file_location("generate_ragas_dataset", SCRIPT_PATH)
script = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = script
SPEC.loader.exec_module(script)


def test_parse_args_defaults_to_existing_docs_and_output():
    args = script.parse_args([])

    assert args.docs_dir == "knowledge_base/documents"
    assert args.output == "knowledge_base/ragas_datasets_mvp.csv"
    assert args.kg_output == "storage/ragas/knowledge_graph.json"
    assert args.raw_kg_output == "storage/ragas/knowledge_graph_raw.json"
    assert args.testset_size == 80
    assert args.query_mode == "mixed"
    assert args.multi_hop_min_contexts == 2
    assert args.multi_hop_max_contexts == 5
    assert args.llm_env_prefix == "DEEPSEEK"
    assert args.embeddings_env_prefix == "EMBEDDINGS"
    assert args.llm_model_env == "DEEPSEEK_FLASH_MODEL"
    assert args.llm_api_key_env == "DEEPSEEK_API_KEY"
    assert args.llm_base_url_env == "DEEPSEEK_BASE_URL"
    assert args.embeddings_model_env == "ZHIPUAI_EMBEDDINGS_MODEL"
    assert args.embeddings_api_key_env == "ZHIPUAI_EMBEDDINGS_API_KEY"
    assert args.embeddings_base_url_env == "ZHIPUAI_EMBEDDINGS_BASE_URL"


def test_parse_args_accepts_multi_hop_query_mode():
    args = script.parse_args([
        "--query-mode",
        "multi-hop-specific",
        "--multi-hop-min-contexts",
        "3",
        "--multi-hop-max-contexts",
        "5",
        "--testset-size",
        "50",
        "--output",
        "knowledge_base/ragas_multihop_candidates_50.csv",
    ])

    assert args.query_mode == "multi-hop-specific"
    assert args.multi_hop_min_contexts == 3
    assert args.multi_hop_max_contexts == 5
    assert args.testset_size == 50
    assert args.output == "knowledge_base/ragas_multihop_candidates_50.csv"


def test_model_config_reads_selected_env_prefix(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-chat")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.example.test")

    config = script.model_config_from_env("DEEPSEEK")

    assert config.model == "deepseek-chat"
    assert config.api_key == "test-key"
    assert config.base_url == "https://api.example.test"


def test_model_config_can_read_explicit_env_names(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_FLASH_MODEL", "deepseek-flash")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.example.test")

    config = script.model_config_from_env_names(
        model_env="DEEPSEEK_FLASH_MODEL",
        api_key_env="DEEPSEEK_API_KEY",
        base_url_env="DEEPSEEK_BASE_URL",
    )

    assert config.model == "deepseek-flash"
    assert config.api_key == "test-key"
    assert config.base_url == "https://api.example.test"


def test_v1_personas_cover_enterprise_question_views():
    personas = script.v1_persona_specs()

    assert len(personas) == 7
    assert [persona["name"] for persona in personas] == [
        "Employee",
        "Team Lead",
        "HR Specialist",
        "Finance Specialist",
        "IT Support Engineer",
        "Information Security Specialist",
        "Internal Developer",
    ]
    assert all(persona["role_description"] for persona in personas)
    assert all("必须使用简体中文提出问题" in persona["role_description"] for persona in personas)
    assert all("不得使用英文提问" in persona["role_description"] for persona in personas)
    assert all("真实工作场景" in persona["role_description"] for persona in personas)
    assert all("不要生成考试式问题" in persona["role_description"] for persona in personas)


def test_v1_query_distribution_focuses_on_single_and_multi_hop_retrieval():
    weights = script.v1_query_distribution_weights()

    assert weights == {
        "SingleHopSpecificQuerySynthesizer": 0.75,
        "MultiHopSpecificQuerySynthesizer": 0.25,
    }


def test_v1_query_distribution_can_be_multi_hop_only():
    weights = script.v1_query_distribution_weights("multi-hop-specific")

    assert weights == {
        "MultiHopSpecificQuerySynthesizer": 1.0,
    }


def test_create_multi_hop_distribution_uses_theme_overlap(monkeypatch):
    class FakeSingleHop:
        def __init__(self, llm=None, **kwargs):
            self.llm = llm
            self.kwargs = kwargs

    class FakeMultiHop:
        def __init__(self, llm=None, **kwargs):
            self.llm = llm
            self.kwargs = kwargs

    fake_synthesizers = types.ModuleType("ragas.testset.synthesizers")
    fake_synthesizers.SingleHopSpecificQuerySynthesizer = FakeSingleHop
    fake_synthesizers.MultiHopSpecificQuerySynthesizer = FakeMultiHop
    fake_synthesizers.MultiHopAbstractQuerySynthesizer = object
    fake_base = types.ModuleType("ragas.testset.synthesizers.base")
    fake_base.QueryStyle = types.SimpleNamespace(PERFECT_GRAMMAR="Perfect grammar")
    fake_prompts = types.ModuleType("ragas.testset.synthesizers.prompts")
    fake_prompts.ThemesPersonasInput = object
    monkeypatch.setitem(sys.modules, "ragas.testset.synthesizers", fake_synthesizers)
    monkeypatch.setitem(sys.modules, "ragas.testset.synthesizers.base", fake_base)
    monkeypatch.setitem(sys.modules, "ragas.testset.synthesizers.prompts", fake_prompts)
    monkeypatch.setattr(script, "adapt_query_distribution_prompts", lambda distribution, **_: distribution)

    distribution = script.create_v1_query_distribution(
        "llm",
        query_mode="multi-hop-specific",
        multi_hop_min_contexts=2,
        multi_hop_max_contexts=5,
    )

    assert len(distribution) == 1
    synthesizer, weight = distribution[0]
    assert weight == 1.0
    assert type(synthesizer).__name__ == "ThemePairMultiHopSpecificSynthesizer"
    assert synthesizer.kwargs["property_name"] == "themes"
    assert synthesizer.kwargs["relation_type"] == "themes_overlap"
    assert synthesizer.kwargs["relation_overlap_property"] == "overlapped_items"
    assert synthesizer.kwargs["min_contexts"] == 2
    assert synthesizer.kwargs["max_contexts"] == 5
    assert "every provided" in synthesizer.llm_context


def test_theme_overlap_items_to_combinations_preserves_fuzzy_pairs():
    combinations = script.theme_overlap_items_to_combinations([
        ("直属主管审批", "直属主管"),
        ("知识库", "知识库管理"),
        ("Risk level", "Risk level"),
    ])

    assert combinations == [
        ["直属主管审批", "直属主管"],
        ["知识库", "知识库管理"],
        ["Risk level"],
    ]


def test_variable_hop_target_count_cycles_through_range():
    counts = [
        script.variable_hop_target_count(index, min_contexts=2, max_contexts=5)
        for index in range(10)
    ]

    assert counts == [2, 3, 4, 5, 2, 3, 4, 5, 2, 3]


def test_expand_theme_overlap_nodes_uses_connected_neighbors():
    adjacency = {
        "A": [("B", ("A-B",)), ("C", ("A-C",))],
        "B": [("A", ("A-B",)), ("D", ("B-D",))],
        "C": [("A", ("A-C",)), ("E", ("C-E",))],
        "D": [("B", ("B-D",))],
        "E": [("C", ("C-E",))],
    }

    nodes, themes = script.expand_theme_overlap_nodes(
        seed_nodes=("A", "B"),
        seed_themes=("A-B",),
        adjacency=adjacency,
        target_contexts=4,
    )

    assert len(nodes) == 4
    assert nodes[:2] == ["A", "B"]
    assert set(nodes).issubset({"A", "B", "C", "D", "E"})
    assert "A-B" in themes
    assert len(themes) >= 3


def test_relationship_builders_include_theme_overlap():
    class FakeCosine:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class FakeOverlap:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    builders = script.create_relationship_builders(FakeCosine, FakeOverlap)

    assert [type(builder).__name__ for builder in builders] == [
        "FakeCosine",
        "FakeOverlap",
        "FakeOverlap",
    ]
    assert builders[1].kwargs["property_name"] == "entities"
    assert builders[2].kwargs["property_name"] == "themes"


def test_resolve_ragas_llm_prefers_generator_wrapper():
    generator = types.SimpleNamespace(llm="ragas-wrapper-llm")

    assert script.resolve_ragas_llm(generator, "raw-langchain-llm") == "ragas-wrapper-llm"


def test_progress_logs_flush_immediately(capsys):
    script.log_progress("building knowledge graph")

    assert capsys.readouterr().out == "[generate_ragas_dataset] building knowledge graph\n"


def test_import_generation_dependencies_logs_import_boundary(monkeypatch):
    langchain_openai = types.ModuleType("langchain_openai")
    langchain_openai.ChatOpenAI = object
    langchain_openai.OpenAIEmbeddings = object
    ragas = types.ModuleType("ragas")
    ragas_testset = types.ModuleType("ragas.testset")
    ragas_testset.TestsetGenerator = object
    monkeypatch.setitem(sys.modules, "langchain_openai", langchain_openai)
    monkeypatch.setitem(sys.modules, "ragas", ragas)
    monkeypatch.setitem(sys.modules, "ragas.testset", ragas_testset)

    messages = []
    monkeypatch.setattr(script, "log_progress", messages.append)

    script.import_generation_dependencies()

    assert messages == [
        "importing ragas (top-level)",
        "imported ragas (top-level)",
        "importing ragas.testset",
        "imported ragas.testset",
        "importing ragas.testset.TestsetGenerator",
        "imported ragas.testset.TestsetGenerator",
        "importing langchain_openai",
        "imported langchain_openai",
    ]


def test_import_generation_dependencies_logs_unexpected_import_exit(monkeypatch):
    original_import = builtins.__import__

    def import_with_exit(name, *args, **kwargs):
        if name == "langchain_openai":
            raise SystemExit("dependency exited during import")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_with_exit)

    messages = []
    monkeypatch.setattr(script, "log_progress", messages.append)

    try:
        script.import_generation_dependencies()
    except RuntimeError:
        pass

    assert messages[-1] == "failed while importing langchain_openai: SystemExit('dependency exited during import')"


def test_import_generation_dependencies_falls_back_to_synthesizers_generate(monkeypatch):
    langchain_openai = types.ModuleType("langchain_openai")
    langchain_openai.ChatOpenAI = object
    langchain_openai.OpenAIEmbeddings = object
    ragas = types.ModuleType("ragas")
    ragas_testset = types.ModuleType("ragas.testset")
    ragas_testset_synthesizers = types.ModuleType("ragas.testset.synthesizers")
    ragas_testset_synthesizers_generate = types.ModuleType("ragas.testset.synthesizers.generate")
    ragas_testset_synthesizers_generate.TestsetGenerator = object
    monkeypatch.setitem(sys.modules, "langchain_openai", langchain_openai)
    monkeypatch.setitem(sys.modules, "ragas", ragas)
    monkeypatch.setitem(sys.modules, "ragas.testset", ragas_testset)
    monkeypatch.setitem(sys.modules, "ragas.testset.synthesizers", ragas_testset_synthesizers)
    monkeypatch.setitem(sys.modules, "ragas.testset.synthesizers.generate", ragas_testset_synthesizers_generate)

    messages = []
    monkeypatch.setattr(script, "log_progress", messages.append)

    _, _, TestsetGenerator = script.import_generation_dependencies()

    assert TestsetGenerator is object
    assert "ragas.testset.TestsetGenerator unavailable; trying ragas.testset.synthesizers.generate" in messages
    assert "imported ragas.testset.synthesizers.generate.TestsetGenerator" in messages


def test_add_dataset_metadata_adds_only_category_and_source_columns():
    df = pd.DataFrame(
        {
            "user_input": ["q1", "q2", "q3"],
            "reference": ["a1", "a2", "a3"],
            "reference_contexts": [["c1"], ["c2"], ["c3"]],
            "synthesizer_name": [
                "single_hop_specific_query_synthesizer",
                "multi_hop_specific_query_synthesizer",
                "multi_hop_abstract_query_synthesizer",
            ],
        }
    )

    enriched = script.add_dataset_metadata(df)

    assert list(enriched.columns) == [
        "user_input",
        "reference",
        "reference_contexts",
        "synthesizer_name",
        "test_category",
        "source",
    ]
    assert enriched["test_category"].tolist() == ["single_hop", "multi_hop", "multi_hop"]
    assert enriched["source"].tolist() == ["ragas_auto", "ragas_auto", "ragas_auto"]


def test_prepare_v1_dataset_keeps_query_styles_and_fills_metadata():
    df = pd.DataFrame(
        {
            "user_input": ["q1", "q2", "q3"],
            "reference": ["a1", "a2", "a3"],
            "reference_contexts": [["c1"], ["c2"], ["c3"]],
            "persona_name": ["employee", None, ""],
            "query_style": ["PERFECT_GRAMMAR", "WEB_SEARCH_LIKE", "MISSPELLED"],
            "query_length": ["SHORT", None, ""],
            "synthesizer_name": [
                "single_hop_specific_query_synthesizer",
                "multi_hop_specific_query_synthesizer",
                "single_hop_specific_query_synthesizer",
            ],
        }
    )

    prepared = script.prepare_v1_dataset(df)

    assert prepared["user_input"].tolist() == ["q1", "q2", "q3"]
    assert prepared["persona_name"].tolist() == ["employee", "", ""]
    assert prepared["query_style"].tolist() == ["PERFECT_GRAMMAR", "WEB_SEARCH_LIKE", "MISSPELLED"]
    assert prepared["query_length"].tolist() == ["SHORT", "", ""]
    assert prepared["test_category"].tolist() == ["single_hop", "multi_hop", "single_hop"]
    assert prepared["source"].tolist() == ["ragas_auto", "ragas_auto", "ragas_auto"]


def test_adapt_query_distribution_prompts_to_chinese():
    class FakeSynthesizer:
        def __init__(self):
            self.adapted = None
            self.prompts = None

        async def adapt_prompts(self, language, llm):
            self.adapted = (language, llm)
            return {"prompt": "Chinese prompt"}

        def set_prompts(self, **prompts):
            self.prompts = prompts

    synthesizer = FakeSynthesizer()

    script.adapt_query_distribution_prompts([(synthesizer, 1.0)], llm="test-llm", language="simplified chinese")

    assert synthesizer.adapted == ("simplified chinese", "test-llm")
    assert synthesizer.prompts == {"prompt": "Chinese prompt"}

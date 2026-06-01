"""Unit tests for PhoenixIntegration and trace contract."""

from knowflow.observability.phoenix import (
    PhoenixIntegration,
    required_retrieval_trace_attributes,
)


def test_trace_url_uses_phoenix_endpoint():
    client = PhoenixIntegration(
        endpoint="http://localhost:6006",
        project_name="knowflow-v1",
        tracer_provider=object(),
    )
    assert client.build_trace_url(trace_id=None) == "http://localhost:6006"


def test_trace_url_can_use_verified_phoenix_redirect_builder():
    client = PhoenixIntegration(
        endpoint="http://localhost:6006",
        project_name="knowflow-v1",
        tracer_provider=object(),
        verified_trace_url_builder=lambda endpoint, _project_name, trace_id: (
            f"{endpoint}/redirects/traces/{trace_id}"
        ),
    )

    assert (
        client.build_trace_url(trace_id="abc123")
        == "http://localhost:6006/redirects/traces/abc123"
    )


def test_hybrid_trace_contract_only_requires_final_candidates():
    contract = required_retrieval_trace_attributes()
    assert contract == {"documents", "metadata", "scores"}

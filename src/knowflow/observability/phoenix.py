"""Phoenix / OpenInference thin wrapper.

Provides:
- PhoenixIntegration: instrument LlamaIndex + LangChain and build trace URLs.
- required_retrieval_trace_attributes: set of required span attribute keys
  for final retrieval candidates (documents, metadata, scores).

Design rules:
- No dense_results, sparse_results, or local trace schema.
- Single-trace UI deep links are NOT a guaranteed stable Phoenix contract;
  fall back to the endpoint when no verified builder is provided.
- Only final candidate attributes are required; no vector/BM25 sub-span
  assertions.
"""

from __future__ import annotations

import logging
from typing import Callable

from openinference.instrumentation.langchain import LangChainInstrumentor
from openinference.instrumentation.llama_index import LlamaIndexInstrumentor

logger = logging.getLogger(__name__)


def required_retrieval_trace_attributes() -> set[str]:
    """Return the canonical set of span attributes for retrieval traces.

    Only final candidate attributes (``documents``, ``metadata``,
    ``scores``) are required.  Intermediate vector or BM25 retrieval
    sub-spans are intentionally excluded from this contract.
    """
    return {"documents", "metadata", "scores"}


class PhoenixIntegration:
    """Thin wrapper for OpenInference instrumentation and Phoenix trace URLs.

    Injects a ``tracer_provider`` into both the LlamaIndex and LangChain
    OpenInference instrumentors.  Trace URL building is delegated to an
    optional ``verified_trace_url_builder`` when the connected Phoenix
    version has a verified deep-link format; otherwise ``build_trace_url``
    falls back to the plain endpoint.

    Parameters
    ----------
    endpoint:
        Phoenix UI endpoint (e.g. ``http://localhost:6006``).
    project_name:
        Phoenix project name used to scope traces.
    tracer_provider:
        OpenTelemetry ``TracerProvider`` that receives the spans.
    verified_trace_url_builder:
        Optional callable with signature
        ``(endpoint, project_name, trace_id) -> str`` that constructs a
        deep-link into the Phoenix trace UI.
    """

    def __init__(
        self,
        endpoint: str,
        project_name: str,
        tracer_provider,
        verified_trace_url_builder: Callable[[str, str, str], str] | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.project_name = project_name
        self.tracer_provider = tracer_provider
        self.verified_trace_url_builder = verified_trace_url_builder

    def instrument(self) -> None:
        """Instrument LlamaIndex and LangChain with OpenInference.

        Both instrumentors receive the same ``tracer_provider`` so that
        spans from either framework land in the same trace.
        """
        LlamaIndexInstrumentor().instrument(tracer_provider=self.tracer_provider)
        LangChainInstrumentor().instrument(tracer_provider=self.tracer_provider)

    def build_trace_url(self, trace_id: str | None) -> str:
        """Build a Phoenix UI trace URL.

        When both *trace_id* and a verified builder are available the
        builder is called; otherwise the raw endpoint is returned.
        """
        if trace_id and self.verified_trace_url_builder:
            return self.verified_trace_url_builder(
                self.endpoint, self.project_name, trace_id
            )
        return self.endpoint

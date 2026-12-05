"""Thin Langfuse wrapper that becomes a no-op when Langfuse keys are not set.

Every chatbot request is traced as:
  finnova-assistant (agent)
    |- input-guardrail (guardrail)
    |- retrieve-policies (retriever)
    |- tool:<name> (tool)          e.g. account_lookup, refund
    |- llm-answer (generation)     model, token usage, cost
    '- output-guardrail (guardrail)
"""
from __future__ import annotations

from contextlib import contextmanager

from .config import langfuse_enabled

_client = None


def get_client():
    global _client
    if _client is None and langfuse_enabled():
        from langfuse import get_client as _gc
        _client = _gc()
    return _client


class _Noop:
    id = None
    trace_id = None

    def update(self, **_):
        return self

    def score(self, **_):
        return None


@contextmanager
def observe(name: str, as_type: str = "span", **kwargs):
    client = get_client()
    if client is None:
        yield _Noop()
        return
    with client.start_as_current_observation(name=name, as_type=as_type, **kwargs) as obs:
        yield obs

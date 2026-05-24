# 06 Runtime RAG

Status: Accepted
Last Updated: 2026-05-24
Owner: KnowFlow

## 职责

Runtime RAG 是 KnowFlow v1 唯一 RAG 行为入口。

Ask API 和 Phoenix Experiment task 必须调用同一套 Runtime RAG，避免普通问答和评估行为分叉。

## 流程

```text
Question
  -> Retrieval
  -> Candidate Nodes
  -> Top-N Context Selection
  -> Context Builder
  -> LLM structured output
  -> Backend validation
  -> Answer / Citation assembly
```

## Context Selection

v1 不做复杂 evidence selector。

规则：

```text
selected_context = candidate_nodes[:context.top_n]
```

v1 不做 token budget 截断。构造 prompt 后如果超过 `llm.context_window`，返回 `context_too_long`，不调用 LLM。

## Response Type

最终响应类型：

```text
grounded_answer
partial_evidence
no_evidence
```

规则：

```text
selected_context 为空:
  后端直接返回 no_evidence
  不调用 LLM
  citations = []

selected_context 非空:
  调用 LLM
  LLM 只能输出 grounded_answer 或 partial_evidence
```

## LLM Structured Output

LLM 输出用 Pydantic 约束：

```python
from typing import Literal
from pydantic import BaseModel, Field


class LLMAnswerDecision(BaseModel):
    response_type: Literal["grounded_answer", "partial_evidence"]
    answer: str = Field(default="")
    used_context_indices: list[int] = Field(default_factory=list)
```

业务校验：

- `grounded_answer`：`answer` 非空，`used_context_indices` 非空，indices 不越界。
- `partial_evidence`：`answer` 可空，`used_context_indices` 忽略。

校验失败最多重试 2 次。每次重试前把错误信息放入临时 `error_feedback` 注入 system prompt，调用后立即清除。超过 2 次仍失败，返回 `llm_output_invalid`。

## Prompt

动态输入用 XML 包裹：

```xml
<question>
...
</question>

<contexts>
  <context index="1" doc_id="a1b2c3d4" title="差旅报销制度" version="v1">
    ...
  </context>
</contexts>
```

LLM 不输出 `no_evidence`，也不直接生成 citations。

## Citation 生成

`grounded_answer`：

- 使用 LLM `answer`。
- 后端根据 `used_context_indices` 从 `selected_context` 生成 citations。

`partial_evidence`：

- 忽略 LLM `answer`。
- 后端输出固定前缀：

```text
当前知识库无法支持回答该问题，以下是可能有关的信息：
```

- 后端拼接全部 `selected_context` 内容。
- citations = 全部 `selected_context`。

`no_evidence`：

- 后端输出固定无证据文案。
- citations = []。

## Citation 字段

v1 citation 至少包含：

```text
doc_id
title
version
quote
```

`quote` v1 可使用完整 selected context content。

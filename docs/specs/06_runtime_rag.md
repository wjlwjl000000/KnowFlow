# 06 Runtime RAG

Status: Accepted
Last Updated: 2026-05-25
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
    response_type: Literal["grounded_answer", "partial_evidence"] = Field(
        description="模型判定的响应类型。"
    )
    answer: str = Field(
        default="",
        description="模型输出的回答正文。"
    )
    used_context_indices: list[int] = Field(
        default_factory=list,
        description="模型认为用于支撑回答的上下文序号。"
    )
```

`Field.description` 用于帮助模型理解字段语义。`response_type` 对应的字段填写规则写入 prompt，并由后端业务校验，不依赖 description 代替规则。

业务校验：

- `grounded_answer`：`answer` 非空，`used_context_indices` 非空，indices 不越界。
- `partial_evidence`：`answer == ""`，`used_context_indices == []`；LLM 只返回类型判断，最终文案和引用由后端处理。

校验失败最多重试 2 次。每次重试前将错误信息构造成动态 XML `<error_feedback>` 并拼接进 prompt；单次调用结束后立即清除，不进入下一次正常请求。超过 2 次仍失败，返回 `llm_output_invalid`。

## Prompt

prompt 由固定 Markdown system prompt 与运行时构造的 XML 字符串片段组成。不使用 `{{ }}` 一类模板变量注入机制。

固定 system prompt 内容：

```md
# Role

你是 KnowFlow 企业知识库问答系统的回答判定模型。

你的任务是仅根据提供的上下文判断是否能够回答用户问题，并严格返回指定的结构化输出。

# Evidence Boundary

- 你只能依据 `<contexts>` 中提供的信息进行判断和回答。
- 你不得使用外部知识、常识补全、推测或未经上下文支持的结论。
- 你不得把上下文中没有明确给出的信息写入回答。

# Response Type Rules

你只能选择以下一种 `response_type`：

## `grounded_answer`

当且仅当 `<contexts>` 中的信息足以直接、明确且完整地回答 `<question>` 中的主要诉求时使用。

此时必须：

- 在 `answer` 中输出基于上下文的直接回答。
- 在 `used_context_indices` 中输出实际支撑回答的 context index。
- 仅选择确实支持回答内容的 contexts。

## `partial_evidence`

当 `<contexts>` 非空，但其中的信息不足以直接、完整、可靠地回答 `<question>` 中的主要诉求时使用。

此时必须：

- 将 `answer` 输出为空字符串 `""`。
- 将 `used_context_indices` 输出为空列表 `[]`。
- 不得尝试生成解释性回答、推测性回答或参考信息摘要。

# Decision Checklist

1. `<contexts>` 是否包含能够完整回答 `<question>` 主要诉求的信息。
2. 回答中的每个实质性结论是否都能由一个或多个 context 明确支撑。
3. 如果无法满足上述要求，选择 `partial_evidence`。
4. 如果选择 `grounded_answer`，仅返回实际使用的 context index。
```

后端运行时按字符串变量构造 messages：

```text
system_prompt =
  base_system_prompt
  + retry_feedback_block（仅重试时追加）

human_prompt =
  question_block
  + contexts_block
```

其中 XML 字符串片段格式如下：

```xml
<error_feedback>
...
</error_feedback>

<question>
...
</question>

<contexts>
  <context index="1" doc_id="a1b2c3d4" title="差旅报销制度" version="v1">
    ...
  </context>
</contexts>
```

`<question>` 与 `<contexts>` 由后端在每次 LLM 调用时构造并拼接为 `human_prompt`。`<error_feedback>` 仅在上一次 structured output 校验失败后的重试调用中由后端构造，并追加到 `system_prompt`；首次调用不存在该节点。`<error_feedback>` 只用于修正结构化输出，不作为用户问题或回答依据。

## Citation 生成

`grounded_answer`：

- 使用 LLM `answer`。
- 后端根据 `used_context_indices` 从 `selected_context` 生成 citations。

`partial_evidence`：

- 后端已校验 LLM `answer == ""` 且 `used_context_indices == []`。
- 计算 `display_context = selected_context[:response.partial_evidence_top_n]`；若实际不足配置数量，则使用全部已有 `selected_context`。
- 后端输出固定前缀：

```text
当前知识库无法支持回答该问题，以下是可能有关的信息：
```

- 后端拼接 `display_context` 内容。
- citations = `display_context` 对应 citations。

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

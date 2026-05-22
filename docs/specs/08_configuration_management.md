# 配置管理

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 v1 配置文件组织和运行配置 preset 行为。

## 当前决策

v1 使用文件配置，不做配置编辑 UI。

配置文件读取后必须先转换为 Pydantic model 并完成校验，才能进入运行链路。

配置结构：

```text
configs/
  run_presets.yaml
  ragas.yaml
  observability.yaml
  prompts/
    prompts.yaml
    answer_v1.md
```

## 运行配置 Preset

`configs/run_presets.yaml` 定义命名运行配置。

每个 preset 加载后必须校验为 `RunPreset` model。

示例：

```yaml
presets:
  hybrid_top5_balanced:
    chunk_strategy: markdown_heading_v1
    retriever_type: hybrid
    top_k: 5
    embedding_model: text-embedding-xxx
    vector_weight: 0.5
    keyword_weight: 0.5
    retrieval_weight: 0.7
    authority_weight: 0.3
    authority_level_weight: 0.5
    version_weight: 0.5
    llm_model: primary_llm
    fallback_llm_model: stronger_backup_llm
    fallback_policy:
      enabled: true
      trigger_on:
        - timeout
        - rate_limit
        - server_error
        - structured_output_failure
      max_fallback_attempts: 1
    prompt_id: answer_v1

  keyword_top5:
    chunk_strategy: markdown_heading_v1
    retriever_type: keyword
    top_k: 5
    embedding_model: text-embedding-xxx
    vector_weight: 0.0
    keyword_weight: 1.0
    retrieval_weight: 0.7
    authority_weight: 0.3
    authority_level_weight: 0.5
    version_weight: 0.5
    llm_model: primary_llm
    fallback_llm_model: stronger_backup_llm
    fallback_policy:
      enabled: true
      trigger_on:
        - timeout
        - rate_limit
        - server_error
        - structured_output_failure
      max_fallback_attempts: 1
    prompt_id: answer_v1

  vector_top5:
    chunk_strategy: markdown_heading_v1
    retriever_type: vector
    top_k: 5
    embedding_model: text-embedding-xxx
    vector_weight: 1.0
    keyword_weight: 0.0
    retrieval_weight: 0.7
    authority_weight: 0.3
    authority_level_weight: 0.5
    version_weight: 0.5
    llm_model: primary_llm
    fallback_llm_model: stronger_backup_llm
    fallback_policy:
      enabled: true
      trigger_on:
        - timeout
        - rate_limit
        - server_error
        - structured_output_failure
      max_fallback_attempts: 1
    prompt_id: answer_v1
```

中文界面名称：`运行配置`。技术字段：`config_preset_id`。

`prompt_id` 指向 Prompt 模板注册表中的模板 ID。运行配置不得通过 `prompt_version` 或文件名拼接规则隐式推断模板路径。

Run preset 校验规则：

- `retriever_type` 必须是 `keyword`、`vector` 或 `hybrid`。
- `top_k` 必须是正整数。
- `embedding_model` 必须非空。
- `keyword_weight + vector_weight` 应等于 `1.0`。
- `retrieval_weight + authority_weight` 应等于 `1.0`。
- `authority_level_weight + version_weight` 应等于 `1.0`。
- `llm_model` 必须非空。
- `prompt_id` 必须非空，并能在 Prompt 模板注册表中找到。
- 如果 `fallback_policy.enabled = true`，`fallback_llm_model` 必须非空。
- `fallback_policy.max_fallback_attempts` 必须是非负整数，且只统计备用模型回答尝试次数，不统计 structured output 修复调用。
- `fallback_policy.trigger_on` 只能包含 `timeout`、`rate_limit`、`server_error`、`structured_output_failure`。

## 角色注册表

角色注册表是 v1 运行期角色校验的 source of truth。v1 使用固定角色集合，不提供角色配置 UI。

当前固定角色集合由 `novatech_enterprise_docs/metadata/documents.json` 中已有的 `access_roles` 初始化设计，但实现期只以角色注册表做校验来源。Golden dataset 不反向扩展角色集合；如果 golden case 使用注册表外角色，应视为 golden dataset 数据错误。

固定角色集合：

```text
employee
manager
hr
finance
it_admin
security
developer
agent_runtime
admin
```

角色含义：

| 角色 | 含义 |
|---|---|
| `employee` | 普通员工。 |
| `manager` | 管理者。 |
| `hr` | 人力资源相关人员。 |
| `finance` | 财务相关人员。 |
| `it_admin` | IT 管理或运维人员。 |
| `security` | 安全、合规或信息安全相关人员。 |
| `developer` | 开发者或平台集成维护人员。 |
| `agent_runtime` | Agent / 工具运行时使用的系统角色。 |
| `admin` | 系统级管理角色。 |

文档 metadata、golden case、API 请求、前端角色选择和 Chroma metadata 展开字段必须使用同一角色集合。

如果源数据或请求中出现角色注册表外的值，应在加载或 API 校验阶段失败，不得静默映射、猜测或自动归类。

## 模型降级 / 切换配置

`fallback_llm_model` 用于 generation 阶段的备用模型切换。它不是检索、权限、配置或数据错误的兜底方案。

触发范围：

- 主 LLM timeout。
- 主 LLM 429 / rate limit。
- 主 LLM 5xx / server error。
- 主 LLM structured output 修复后仍失败。

禁止触发 fallback 的场景：

- 检索结果为空。
- 权限过滤后无可用 chunk。
- 配置非法。
- `prompt_id` 不存在。
- Pydantic model 字段校验失败。
- 索引损坏。
- 用户问题超出知识库范围。

v1 支持一个备用模型和一次 fallback attempt，不支持多级 fallback chain，也不提供 UI 编辑 fallback 策略。

## Ragas 配置

`configs/ragas.yaml` 定义默认启用的 Ragas metrics。

Ragas 配置加载后必须校验为 `RagasConfig` model。

`RagasConfig` 可选定义 evaluator LLM 和 evaluator embedding。缺省时分别继承 `RunPreset.llm_model` 和 `RunPreset.embedding_model`。创建 `EvaluationRun` 时，后端必须将 resolved evaluator model 和 embedding 写入 `EvaluationRun.config` 快照。

指标展示权重属于前端视图配置，不持久化到 EvaluationRun。

## 观测配置

`configs/observability.yaml` 定义可选后端观测集成。v1 允许使用 Phoenix / OpenInference 方法框架采集和导出 trace，但不嵌入 Phoenix UI，也不把 Phoenix 作为 Evaluation 主页面。

示例：

```yaml
phoenix:
  enabled: false
  project_name: knowflow-v1
  endpoint: http://localhost:6006
```

加载规则：

- 观测配置加载后必须校验为 Pydantic model。
- `phoenix.enabled = false` 时，不进行外部观测导出。
- `phoenix.enabled = true` 时，`project_name` 和 `endpoint` 必须非空。
- 观测配置非法时，应在启动或配置加载阶段失败；不得在运行中静默切换为默认 endpoint。
- Phoenix 相关 token、API key 或私有凭据不得写入仓库内配置文件。

边界：

- Phoenix / OpenInference 只用于后端 trace/span 采集和外部导出。
- KnowFlow Trace、EvaluationRun 和 EvaluationCaseResult 仍是产品 UI 与评估结果的 source of truth。
- v1 不提供观测配置编辑 UI。
- v1 不同步 Phoenix datasets、experiments 或 prompts。
- v1 不通过 Phoenix UI 替代 KnowFlow Trace Inspector、Run Detail、Case Detail 或 Optimization。

## Prompt 模板

`configs/prompts/prompts.yaml` 定义 Prompt 模板注册表。

Prompt 模板注册表加载后必须校验为 `PromptRegistry` model。

示例：

```yaml
prompts:
  answer_v1:
    type: answer
    version: v1
    file: answer_v1.md
```

字段含义：

- `prompt_id`：运行配置中引用的模板 ID，例如 `answer_v1`。
- `type`：模板服务的链路环节，v1 至少包含 `answer`。
- `version`：模板自身版本。
- `file`：相对于 `configs/prompts/` 的 Markdown 模板文件路径。

`configs/prompts/answer_v1.md` 存储 Answer Agent 系统提示词模板。

加载规则：

- run preset 必须通过 `prompt_id` 选择模板。
- `prompt_id` 必须存在于 `configs/prompts/prompts.yaml`。
- `file` 指向的模板文件必须存在。
- 如果注册表缺失、`prompt_id` 不存在或模板文件不存在，应在加载配置时失败。
- 不得根据 `prompt_id`、`version` 或命名约定自动拼接模板路径。

Prompt 组装使用固定顺序字符串拼接：

```text
# Role

# Workflow

# Rules

# Authority

<context>
  <chunk id="...">
  ...
  </chunk>
</context>
```

静态指令使用 Markdown。动态上下文使用 XML 风格标签。

## 开放问题

- v1 配置管理暂无开放问题。具体模型名称、embedding 模型名称和 Ragas 版本将在实现 spike 中锁定，见 [技术选型](13_technical_stack.md)。

## 变更记录

- 2026-05-22: 增加可选观测配置，限定 Phoenix / OpenInference 只作为后端观测方法框架，不嵌入 Phoenix UI。
- 2026-05-22: 明确角色注册表按 `documents.json` 的 `access_roles` 设计，golden dataset 不反向扩展角色集合。
- 2026-05-22: 明确角色注册表是 v1 角色集合 source of truth，并将角色集合与源数据中的 `hr`、`it_admin`、`developer`、`agent_runtime` 对齐。
- 2026-05-22: 根据技术选型关闭配置管理的技术栈开放问题。
- 2026-05-22: 明确 v1 固定角色集合，并将 `embedding_model` 纳入 RunPreset。
- 2026-05-22: 增加 `fallback_llm_model` 和 `fallback_policy`，用于 generation 阶段受控模型切换。
- 2026-05-22: 明确配置文件加载后必须转换为 Pydantic model，并补充 RunPreset、PromptRegistry、RagasConfig 校验要求。
- 2026-05-22: 增加 Prompt 模板注册表，运行配置从 `prompt_version` 改为显式 `prompt_id`。
- 2026-05-22: 运行配置 preset 增加 `authority_level_weight` 和 `version_weight`。
- 2026-05-22: 运行配置 preset 增加 `retrieval_weight` 和 `authority_weight`。
- 2026-05-21: 初始化并确认配置管理设计。

# 09 Evaluation

Status: Accepted
Last Updated: 2026-07-19
Owner: KnowFlow

## 职责

Evaluation 模块负责 Ragas 测试集、Phoenix dataset、Phoenix `run_experiment` 和 Ragas evaluators。

它不自建 Evaluation 页面，也不保存 evaluator result。

## Ragas Dataset

测试集路径：

```text
knowledge_base/ragas_dataset.csv
```

测试集是受控评估资产：

- 初始生成一次。
- 维护或新增数据集时显式改动。
- Ask、index、evaluation run 不隐式修改。

Ragas 自动生成字段：

```text
user_input
reference_contexts
reference
persona_name
query_style
query_length
synthesizer_name
test_category
source
```

语义映射：

```text
question = user_input
reference = reference
reference_contexts = reference_contexts
```

## Phoenix Dataset 导入

导入情况：

- 初始导入：导入最开始的黄金数据集。
- 维护导入：维护人员人工维护 CSV 后导入。
- 自动导入：进阶阶段由系统自动生成数据后导入。

v1 主要支持初始导入和维护导入。

去重规则：

```text
如果 Phoenix dataset 已存在相同 user_input，则跳过，不覆盖。
```

## Evaluators

v1 使用 Ragas，指标按评估模式配置：

**RuntimeRAG（5 指标）：**
```text
faithfulness
context_precision
non_llm_context_recall
reference_claim_recall          # reference 关键事实覆盖率
reference_fact_f2               # 严格 answer-reference 对齐诊断
```

**AgenticRAG（5 指标）：**
```text
faithfulness
non_llm_context_recall
reference_claim_recall
reference_fact_f2
cache_hit_rate
```

> AgenticRAG 不含 `context_precision`：source_pool 的 chunk 均为系统自动沉淀的已召回证据，precision 天然趋近 1.0，无区分度。
> `reference_claim_recall` 是主回答覆盖指标：仅将 reference 拆成高原子度、高覆盖度的事实，并逐条判断 answer 是否蕴含这些事实。answer 的额外内容不会影响该分数。
> `reference_fact_f2` 保留 Ragas 内置 AnswerCorrectness，配置为 `weights=[1.0, 0.0]`、`beta=2.0`。它会将 answer 中 reference 未覆盖的事实记为 FP，因此只作为严格对齐诊断，不再代表一般意义上的回答正确率。
> `faithfulness` 继续独立判断 answer 中的陈述是否能由实际召回 contexts 支撑。

指标组合通过 `configs/config.yaml` 的 `evaluation.evaluator_sets` 配置，按 `--mode` 参数（`runtime_rag` / `agentic_rag`）调度。

## Task

Phoenix `run_experiment` 的 task 按 mode 分发：

- `runtime_rag`：调用 `RuntimeRAGService.ask()`，输出含 `answer`、`response_type`、`citations`、`selected_context`
- `agentic_rag`：调用 `AgenticRAGService.ask()`，输出含 `answer`（answerable + unanswerable 拼接）、`sources`（原文 content 列表）

Agentic RAG 的 clean-final A/B 变体保持 slot planning、检索、write 和 `source_pool` 不变。在 required slot 已收敛且已读取 final slot memory 后，服务使用同一模型发起一次无工具、无 Agent 历史的最终整合调用；该调用的动态输入仅为 `user_input` 与 final slot memory。它不接收 raw chunks、知识记忆、reference 或 reference contexts，评估 faithfulness 时仍使用原 `source_pool`。

Ragas evaluator 通过 `_context_contents()` 适配双模式 contexts 提取：RuntimeRAG 从 `selected_context` 取 content，AgenticRAG 直接消费 `sources`。

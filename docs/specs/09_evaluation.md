# 09 Evaluation

Status: Accepted
Last Updated: 2026-05-24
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

v1 只使用 Ragas：

```text
faithfulness
answer_relevancy
context_precision
context_recall
```

每个 Phoenix evaluator 只计算一个 Ragas metric，并返回 float。

v1 不做 custom evaluators，不做 `citation_hit`、`expected_doc_match`、`expected_chunk_match`、`response_type_correct`。

## Task

Phoenix `run_experiment` 的 task 调用 Runtime RAG。

task output 至少包含：

```text
answer
response_type
citations
selected_context
```

Ragas evaluator 默认从 `selected_context` 提取 content 列表作为 contexts，各 metric 按需读取 `user_input`、`reference`、`reference_contexts`、`answer`。

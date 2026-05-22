# v1 范围

Status: Accepted
Last Updated: 2026-05-21
Owner: KnowFlow

## 目的

定义 v1 的产品边界和主流程。

## 当前决策

v1 必须跑通完整可靠性闭环：

```text
用户输入 -> 检索 -> 权威排序 -> 上下文构建 -> 带引用回答 -> Trace 透明化 -> Ragas 评估 -> 优化分析
```

v1 使用 `novatech_enterprise_docs/` 中的 8 份 NovaTech 企业文档：

- 员工手册
- 请假与考勤制度
- 差旅报销制度 v1
- 差旅报销制度 v2
- IT 工单处理规范
- 信息安全规范
- 内部 API 与工具说明
- 员工服务 FAQ

v1 包含两个产品入口：

- Ask：模拟员工问答入口。
- Evaluate：运行评估集、检查 Trace、比较评估运行、分析优化结果。

v1 优先验证检索和上下文正确性。回答的自然度和文风是次要目标。

## 当前流程

Ask 流程：

```text
question + user_role
-> 检索候选 chunk
-> 应用角色权限与权威过滤
-> 构建 prompt context
-> 生成结构化答案
-> 持久化 trace
-> 前端通过 trace_id 轮询并在 completed Trace 中读取 AnswerOutput
```

Evaluate 流程：

```text
dataset + run preset + Ragas metrics
-> 对每条 case 执行 Ask 流程
-> 收集 trace 和 answer
-> 运行 Ragas 评估
-> 保存 EvaluationRun 和 EvaluationCaseResult
-> 展示指标与优化分析
```

## 开放问题

- v1 范围暂无开放问题。

## 变更记录

- 2026-05-21: 初始化并确认 v1 范围。

# KnowFlow PRD

Status: Accepted
Last Updated: 2026-05-21
Owner: KnowFlow

## 目的

本文档是 KnowFlow v1 的产品总览。它用于快速说明产品目标、用户、范围和成功标准。

详细字段、接口、页面和评估规则以 `docs/specs/` 中的分板块 spec 为准。

## 产品定位

KnowFlow 是面向企业内部知识密集型团队的 RAG 与上下文工程系统。它不是通用聊天机器人，而是用于验证企业知识如何被可靠检索、组织、引用、追踪和评估的知识底座系统。

核心价值：

- 让员工获得有来源、可核验的企业制度和流程答案。
- 让平台开发者和知识治理人员看到检索、上下文构建和回答引用的全过程。
- 通过评估结果和成本-性能分析持续优化 RAG 配置。

详细设计见：[产品定位](specs/01_product_positioning.md)。

## v1 目标

v1 跑通以下闭环：

```text
用户输入 -> 检索 -> 权威排序 -> 上下文构建 -> 带引用回答 -> Trace 透明化 -> Ragas 评估 -> 优化分析
```

v1 优先验证检索、上下文选择、引用和评估可靠性，不优先追求完整业务流程自动化。

详细设计见：[v1 范围](specs/02_v1_scope.md)。

## 用户与使用场景

v1 面向两类使用者：

- 员工问答模拟用户：在 Ask 页面提出制度、流程、FAQ、内部工具文档相关问题。
- 平台开发者/知识治理用户：在 Evaluate 中查看 Trace、评估结果、评估运行对比和优化曲线。

v1 通过页面选择 `user_role` 模拟角色权限。真实账号体系后置。

## 核心功能

v1 包含：

- 企业文档加载与元数据解析。
- Markdown 结构化切分与索引。
- 关键词 + 向量混合检索。
- 权威级别、版本和角色权限感知排序。
- 结构化答案输出与引用。
- Trace 过程透明化。
- Ragas-first 批量评估。
- EvaluationRun / EvaluationCaseResult 结果保存。
- 指标对比表和成本-性能 Pareto 曲线。

详细设计见：

- [模块边界](specs/03_module_boundaries.md)
- [数据结构](specs/04_data_structures.md)
- [前端页面](specs/06_frontend_pages.md)
- [评估与 Pareto](specs/07_evaluation_and_pareto.md)

## 成功标准

v1 成功的标准不是“像聊天机器人一样会聊”，而是：

- 能稳定从 8 份企业文档中检索出相关 chunk。
- 能正确处理新版/旧版、FAQ/正式制度、角色可见性等上下文工程问题。
- 能返回带引用的结构化答案。
- 能让用户展开查看检索、排序、上下文构建和生成过程。
- 能用 Ragas 对不同运行配置进行批量评估。
- 能用 token usage 与 Ragas 指标绘制成本-性能优化视图。

## 明确不做

v1 不做登录账号、多租户、文档上传 UI、在线文档编辑、真实业务工具执行、真实 MCP/Skill 编排、自定义 Agent-as-a-Judge 和生产部署架构。

详细设计见：[明确不做事项](specs/09_out_of_scope.md)。

## 设计来源

当前 PRD 是总览文档。具体设计以以下文档为准：

- [Spec 索引](specs/00_index.md)
- [产品定位](specs/01_product_positioning.md)
- [v1 范围](specs/02_v1_scope.md)
- [前端页面](specs/06_frontend_pages.md)
- [评估与 Pareto](specs/07_evaluation_and_pareto.md)
- [明确不做事项](specs/09_out_of_scope.md)

## 变更记录

- 2026-05-21: 初始化 PRD 总览。

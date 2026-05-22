# 明确不做事项

Status: Accepted
Last Updated: 2026-05-22
Owner: KnowFlow

## 目的

定义 v1 明确不构建的范围。

## 当前决策

v1 不包含：

- 登录或账号系统
- 真实企业权限管理
- 多租户组织管理
- 知识库上传 UI
- 在线文档编辑
- 在线 YAML/配置编辑
- 超出 Evaluate/Optimization 的复杂 Dashboard
- 真实报销、请假或 IT 工单执行
- 真实 MCP/Skill 编排
- 自定义 Agent-as-a-Judge 与工具调用评估
- 业务工作流自动化
- 生产部署架构
- Trace replay 或 generation-only replay
- 自动恢复失败 run 或自动补跑失败 case
- 复杂分布式熔断和集中告警系统
- Phoenix UI 嵌入、Phoenix 代理页面或 Phoenix 作为 Evaluation 主页面
- Phoenix datasets、experiments 或 prompts 与 KnowFlow 的双向同步

v1 仍包含基于 `user_role` 和文档 `access_roles` 的角色感知模拟过滤。

内部 API/工具文档只作为知识来源参与检索与引用，不作为可执行业务工具。

v1 可以可选使用 Phoenix / OpenInference 作为后端观测方法框架，用于导出 trace/span 供开发者外部调试。该能力不改变 KnowFlow 前端信息架构，不替代 KnowFlow Trace、EvaluationRun 或 EvaluationCaseResult。

## 后续候选能力

后续潜在扩展：

- 基于账号的角色解析
- 文档上传与导入 UI
- 自定义 Judge Agent 与工具调用
- MCP/Skill 注册表
- 草稿和工单类工作流执行
- 更完整的观测与实验追踪技术栈，包括 Phoenix UI 深度集成、外部实验管理和 prompt 管理

## 开放问题

- v1 排除范围暂无开放问题。

## 变更记录

- 2026-05-22: 明确 v1 不嵌入 Phoenix UI，但允许可选使用 Phoenix / OpenInference 后端观测方法框架。
- 2026-05-22: 明确 v1 不做 Trace replay、自动恢复和复杂熔断系统。
- 2026-05-21: 初始化并确认明确不做事项。

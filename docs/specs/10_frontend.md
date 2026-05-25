# 10 Frontend

Status: Accepted
Last Updated: 2026-05-25
Owner: KnowFlow

## 职责

Frontend v1 只实现 Ask 页面 MVP 和 Phoenix 外链入口。

不实现 Trace viewer、Evaluation 页面、Experiment dashboard 或 Ask 历史页。

## Ask 页面

展示：

- 问题输入框。
- 提交按钮。
- 运行状态。
- 最终答案。
- 引用来源。
- 总 token。
- latency。
- 错误信息。
- Phoenix trace 外链。

## 响应展示

`grounded_answer`：

- 展示 final answer。
- 展示 citations。

`partial_evidence`：

- 展示后端生成的 final answer。
- 展示 final answer 中实际拼接的 `display_context` 对应 citations。

`no_evidence`：

- 展示固定 no evidence 文案。
- 不展示 citations。

## Citation 展示

最小展示：

```text
[1] title / version
    quote
```

## Phoenix 外链

- 全局入口可以跳转 `phoenix.endpoint`。
- Ask 页面收到 SSE trace 事件后显示“在 Phoenix 中查看 Trace”。
- 不使用 iframe 嵌入 Phoenix。
- 前端不直接依赖 Phoenix SDK。

---
doc_id: internal_api_tool_docs
title: 星环科技内部 API 与工具说明
version: v1.0
effective_date: 2026-01-01
owner_department: Platform Engineering
authority_level: api_reference
access_roles: developer, it_admin, finance, hr, agent_runtime
tags: api, tool, function-calling, mcp, skill
---
<!-- 本文档为用于 AI Agent/RAG/Workflow/Evaluation 项目演示的虚拟企业仿真文档，不对应任何真实公司内部制度。 -->

# 星环科技内部 API 与工具说明

## 1. 目的

本文档描述星环科技内部 AI 助手可调用的标准化工具。工具用于支持制度查询、员工信息查询、请假申请草稿、报销申请草稿、IT 工单创建和审批状态查询。

所有工具均应通过 Tool Registry 暴露给 Agent。工具调用必须进行参数校验、风险等级判断、调用日志记录和错误处理。高风险工具不得在用户未确认时自动执行。

## 2. 通用调用约定

### 2.1 请求字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| tool_name | string | 是 | 工具名称 |
| request_id | string | 是 | 本次调用唯一 ID |
| caller_agent | string | 是 | 调用工具的 Agent 名称 |
| user_id | string | 是 | 当前用户 ID |
| arguments | object | 是 | 工具参数 |

### 2.2 响应字段

| 字段 | 类型 | 说明 |
|---|---|---|
| success | boolean | 调用是否成功 |
| data | object | 成功时返回数据 |
| error_code | string | 失败时返回错误码 |
| error_message | string | 失败原因 |
| risk_level | string | low / medium / high |

## 3. 工具清单

| 工具名 | 作用 | 风险等级 | 是否需要用户确认 |
|---|---|---|---|
| get_employee_profile | 查询员工基础信息 | low | 否 |
| query_policy | 查询制度文档 | low | 否 |
| calculate_reimbursement_limit | 计算差旅报销标准 | medium | 否 |
| create_expense_draft | 创建报销申请草稿 | medium | 是 |
| create_leave_draft | 创建请假申请草稿 | medium | 是 |
| create_it_ticket | 创建 IT 工单 | medium | 是 |
| query_approval_status | 查询审批状态 | low | 否 |
| request_data_export | 创建客户数据导出申请 | high | 是，且需安全复核 |

## 4. 工具定义

### 4.1 get_employee_profile

查询员工基本信息，用于判断职级、部门、主管、假期余额和权限范围。

```json
{
  "tool_name": "get_employee_profile",
  "arguments": {
    "employee_id": "E10086"
  }
}
```

成功返回：

```json
{
  "success": true,
  "data": {
    "employee_id": "E10086",
    "name": "张晨",
    "department": "Customer Success",
    "level": "L3",
    "manager_id": "E10001",
    "annual_leave_balance": 6.5
  },
  "risk_level": "low"
}
```

### 4.2 query_policy

根据自然语言问题或标签查询制度文档。该工具只返回员工有权限访问的文档片段。

必填参数：`query`。可选参数：`tags`、`top_k`、`employee_id`。

### 4.3 calculate_reimbursement_limit

根据城市、职级、出差类型和日期计算报销标准。

```json
{
  "destination_city": "上海",
  "employee_level": "L3",
  "start_date": "2026-03-10",
  "end_date": "2026-03-12",
  "is_emergency_trip": false
}
```

返回字段包括住宿标准、餐补标准、市内交通说明和是否需要超标审批。

### 4.4 create_expense_draft

创建报销申请草稿。该工具不会正式提交报销，只生成草稿编号。正式提交需要用户确认和主管审批。

必填参数：

| 参数 | 类型 | 说明 |
|---|---|---|
| employee_id | string | 员工 ID |
| destination_city | string | 出差城市 |
| start_date | date | 开始日期 |
| end_date | date | 结束日期 |
| expense_items | array | 费用项目 |
| business_purpose | string | 业务目的 |

### 4.5 create_leave_draft

创建请假申请草稿。缺少假期类型、起止日期或员工 ID 时返回 `MISSING_REQUIRED_FIELD`。

### 4.6 create_it_ticket

创建 IT 工单。若优先级为 P1 或分类为安全事件，系统自动通知 IT 值班人员和安全响应团队。

### 4.7 request_data_export

创建客户数据导出申请。该工具为高风险工具，必须经过用户确认、安全复核和数据 owner 审批。AI 助手不得直接执行数据导出，只能创建申请草稿。

## 5. 错误码

| error_code | 含义 | 建议处理 |
|---|---|---|
| MISSING_REQUIRED_FIELD | 缺少必填字段 | 追问用户补充信息 |
| PERMISSION_DENIED | 当前用户无权限 | 说明权限限制，不继续调用 |
| POLICY_NOT_FOUND | 未找到相关制度 | 建议联系制度 owner |
| INVALID_DATE_RANGE | 日期范围无效 | 要求用户重新提供日期 |
| HIGH_RISK_CONFIRMATION_REQUIRED | 高风险操作需确认 | 生成确认提示 |
| TOOL_TIMEOUT | 工具超时 | 可重试一次或建议人工处理 |

## 6. Agent 调用要求

Agent 调用工具前必须完成参数校验。若工具风险等级为 medium 或 high，应在用户确认后再执行。所有工具调用必须记录 trace，包括工具名、参数、返回、错误、耗时和调用 Agent。

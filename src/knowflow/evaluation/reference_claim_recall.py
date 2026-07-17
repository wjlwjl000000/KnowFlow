"""Reference claim coverage metric for answer evaluation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ragas.metrics.collections.base import BaseMetric
from ragas.metrics.collections.factual_correctness.util import (
    ClaimDecompositionInput,
    ClaimDecompositionOutput,
    ClaimDecompositionPrompt,
    NLIStatementInput,
    NLIStatementOutput,
    StatementFaithfulnessAnswer,
)
from ragas.metrics.result import MetricResult

if TYPE_CHECKING:
    from ragas.llms.base import InstructorBaseRagasLLM


# ---------------------------------------------------------------------------
# Chinese NLI prompt — replaces Ragas' default English NLIStatementPrompt
# ---------------------------------------------------------------------------

_CHINESE_NLI_INSTRUCTION = """\
你的任务是判断一系列"待验证陈述"是否被"模型回答"所覆盖。对每条陈述返回 verdict=1（覆盖）或 0（未覆盖）及理由。

覆盖判定标准（逐条适用）：
- 等价改写：表述不同但制度含义相同 → 1。例如"需部门负责人审批"与"由直属主管确认"在制度中等价时判定为覆盖。
- 范围包含：回答中的描述在逻辑上包含陈述中的范围 → 1。例如回答说"L3 及以上需审批"，陈述说"L4 需审批"，判定为覆盖。
- 同义术语：回答使用不同但同义的术语表达了陈述的核心事实 → 1。
- 关键约束完整：回答必须覆盖陈述中的所有关键限定（主体、动作、条件、对象、边界）。缺失任一关键限定 → 0。
- 部分提及但不完整：回答提到了陈述的主题但缺少关键约束 → 0。例如陈述说"AI 助手不能直接授予权限"，回答只说"AI 助手生成草稿"但未涉及权限授予的边界，判定为未覆盖。
- 未提及或矛盾 → 0。"""

_CHINESE_NLI_EXAMPLES: list[dict] = [
    {
        "context": "员工因客户指定地点导致住宿超标时，应在报销时附加超标说明，由部门负责人审批。L3 及以上员工不能自行审批本人的超标申请。",
        "statements": [
            "客户指定地点导致住宿超标时需要部门负责人审批。",
            "L3 员工可以审批自己的超标住宿申请。",
            "超标报销只需提交发票即可。",
            "超标住宿需要附加说明材料。",
        ],
        "verdicts": [1, 0, 0, 1],
        "reasons": [
            "回答明确说'由部门负责人审批'，覆盖了陈述中的审批要求。",
            "回答明确说'L3 及以上员工不能自行审批本人申请'，与陈述矛盾。",
            "回答提到了附加超标说明，但未提及发票要求，未覆盖该陈述。",
            "回答中'附加超标说明'与陈述中'附加说明材料'为等价表述，判定为覆盖。",
        ],
    },
    {
        "context": "现场工程师在客户现场临时访问客户数据时，AI 助手可以生成访问申请草稿并要求用户补充授权信息，但不能直接授予访问权限或绕过安全复核流程。",
        "statements": [
            "AI 助手可以生成客户数据访问申请草稿。",
            "AI 助手可以直接授予客户数据访问权限。",
            "访问客户数据需要安全复核。",
            "AI 助手会要求用户补充授权信息。",
        ],
        "verdicts": [1, 0, 1, 1],
        "reasons": [
            "回答明确说'AI 助手可以生成访问申请草稿'，覆盖该陈述。",
            "回答明确说'不能直接授予访问权限'，与陈述矛盾。",
            "回答提到'不能绕过安全复核流程'，间接表明需要安全复核，范围包含关系，判定覆盖。",
            "回答明确说'要求用户补充授权信息'，覆盖该陈述。",
        ],
    },
]


class ChineseNLIStatementPrompt:
    """中文 NLI prompt，替代 Ragas 默认英文 NLIStatementPrompt。

    针对中文企业制度文本优化：接受等价改写、同义审批表述、范围包含关系，
    减少因英文 prompt + 小模型对中文语义变体的严格字面匹配导致的假阴性。
    """

    def to_string(self, input_data: NLIStatementInput) -> str:
        parts = [_CHINESE_NLI_INSTRUCTION]

        for i, example in enumerate(_CHINESE_NLI_EXAMPLES, 1):
            parts.append(f"## 示例 {i}")
            parts.append(f"模型回答：{example['context']}")
            parts.append("待验证陈述：")
            for j, stmt in enumerate(example["statements"]):
                parts.append(f"  [{j}] {stmt}")
            parts.append("判定结果：")
            for j, (verdict, reason) in enumerate(
                zip(example["verdicts"], example["reasons"])
            ):
                parts.append(f"  [{j}] verdict={verdict} reason={reason}")
            parts.append("")

        parts.append("## 当前输入")
        parts.append(f"模型回答：{input_data.context}")
        parts.append("待验证陈述：")
        for j, stmt in enumerate(input_data.statements):
            parts.append(f"  [{j}] {stmt}")
        parts.append("")
        parts.append(
            "请对每条待验证陈述返回 JSON，格式为 "
            '{"statements": [{"statement": "...", "reason": "...", "verdict": 0或1}, ...]}'
        )

        return "\n".join(parts)


# ---------------------------------------------------------------------------
# ReferenceClaimRecall
# ---------------------------------------------------------------------------


class ReferenceClaimRecall(BaseMetric):
    """Score the fraction of reference claims entailed by the answer.

    The answer is never decomposed, so additional answer content cannot raise
    or lower the score. Faithfulness remains responsible for judging whether
    those additional claims are supported by retrieved evidence.
    """

    llm: "InstructorBaseRagasLLM"

    def __init__(
        self,
        llm: "InstructorBaseRagasLLM",
        name: str = "reference_claim_recall",
        **kwargs,
    ) -> None:
        self.llm = llm
        self.claim_prompt = ClaimDecompositionPrompt()
        self.nli_prompt = ChineseNLIStatementPrompt()
        super().__init__(name=name, **kwargs)

    async def ascore(self, response: str, reference: str) -> MetricResult:
        if not response:
            raise ValueError("response is missing. Please add response to the test sample.")
        if not reference:
            raise ValueError("reference is missing. Please add reference to the test sample.")

        claims = await self._reference_claims(reference)
        if not claims:
            return MetricResult(value=0.0)

        verdicts = await self._verify_reference_claims(claims, response)
        covered = sum(bool(statement.verdict) for statement in verdicts.statements)
        return MetricResult(value=covered / len(claims))

    async def _reference_claims(self, reference: str) -> list[str]:
        prompt_input = ClaimDecompositionInput(
            response=reference,
            atomicity="high",
            coverage="high",
        )
        result = await self.llm.agenerate(
            self.claim_prompt.to_string(prompt_input),
            ClaimDecompositionOutput,
        )
        return result.claims

    async def _verify_reference_claims(
        self, claims: list[str], response: str
    ) -> NLIStatementOutput:
        prompt_input = NLIStatementInput(context=response, statements=claims)
        return await self.llm.agenerate(
            self.nli_prompt.to_string(prompt_input),
            NLIStatementOutput,
        )

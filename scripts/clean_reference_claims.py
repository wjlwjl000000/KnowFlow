"""Clean dataset references by filtering out claims irrelevant to the user question.

Reads a Ragas-format CSV, decomposes each reference into atomic claims,
judges whether each claim directly answers the user question, and outputs
a cleaned CSV with only relevant claims retained.

Usage:
    python scripts/clean_reference_claims.py [--dry-run] [--input FILE] [--output FILE]
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI

load_dotenv()


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------

def _build_llm():
    """Use the same DeepSeek model as agentic RAG for better judgment."""
    return ChatOpenAI(
        model=os.environ.get("DEEPSEEK_PRO_MODEL", "deepseek-v4-pro"),
        api_key=os.environ.get("DEEPSEEK_API_KEY", "not-set"),
        base_url=os.environ.get("DEEPSEEK_BASE_URL", ""),
        temperature=0,
        max_tokens=4096,
    )


# ---------------------------------------------------------------------------
# Prompt — LLM decomposes reference into claims and judges relevance
# ---------------------------------------------------------------------------

CLEANING_SYSTEM_PROMPT = """\
你是数据集质量审核员。将 reference 分解为原子陈述（claims），判断每条陈述是否直接回答了 user_question。

判定原则：偏向严格。宁可误判为 irrelevant（后续可人工补回），不可把 irrelevant 判为 relevant（污染评估）。

relevant 必须同时满足两个条件：
1. 陈述的事实信息对回答用户问题是必要的
2. 陈述的焦点与用户问题的焦点一致

irrelevant 的典型场景（出现任一即判 irrelevant）：
a) 焦点偏移：用户问"AI助手能做什么"，陈述却在说"XX应该在哪里进行""XX由谁负责"等一般性制度事实
b) 过度扩展：陈述涉及用户没问的相邻流程、角色职责、后续步骤
c) 背景知识：陈述提供的是制度背景但不是对用户问题的直接回答
d) 问题重述：陈述只是把用户问题换说法复述一遍

示例一（焦点偏移）：
用户问："AI助手在这两个任务中能协助我做什么？"
- "AI助手可以帮助生成交接清单" → relevant（直接回答AI能做什么）
- "AI助手不能确认设备已归还" → relevant（直接回答AI能力边界）
- "业务资料交接应优先在公司知识库中完成" → irrelevant（这是一般性制度要求，回答的是"在哪交接"，不是AI能力）
- "不应依赖个人网盘、私人邮箱" → irrelevant（同上，一般性制度要求，非AI能力边界）

示例二（过度扩展）：
用户问："使用AI助手时需要遵循哪些信息安全规范？"
- "脱敏总结不能包含原始敏感信息" → relevant（使用AI助手时的安全要求）
- "离职流程应在最后工作日前启动" → irrelevant（这是离职流程本身，不是使用AI助手的规范）

示例三（直接回答）：
用户问："需要哪些审批步骤？"
- "至少需要业务主管确认业务目的合理性" → relevant
- "数据导出流程适用于客户成功、销售等团队" → irrelevant（这是适用范围背景，不是审批步骤）

输出格式（每条陈述之间用 --- 分隔，仅输出以下格式，不要解释）：
[CLAIM]陈述原文
[VERDICT]relevant
[REASON]简述
---
[CLAIM]陈述原文
[VERDICT]irrelevant
[REASON]简述"""


def _build_user_message(user_input: str, reference: str) -> str:
    return f"""<user_question>{user_input}</user_question>

<reference>{reference}</reference>"""


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

_CLAIM_BLOCK_RE = re.compile(
    r"\[CLAIM\](.*?)\n\[VERDICT\](.*?)\n\[REASON\](.*?)(?=\n---|\n\[CLAIM\]|\Z)",
    re.DOTALL,
)


def _parse_claims(text: str) -> list[dict]:
    """Parse [CLAIM]/[VERDICT]/[REASON] blocks from LLM output."""
    text = text.strip()
    if text.startswith("```"):
        end = text.rfind("```")
        if end > 3:
            text = text[text.index("\n") + 1 : end].strip()
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    claims = []
    for m in _CLAIM_BLOCK_RE.finditer(text):
        claim_text = m.group(1).strip()
        verdict = m.group(2).strip().lower()
        reason = m.group(3).strip()
        if claim_text and verdict in ("relevant", "irrelevant"):
            claims.append({
                "claim": claim_text,
                "verdict": verdict,
                "reason": reason,
            })
    return claims


def _join_claims(claims: list[str]) -> str:
    """Join claim texts into a coherent reference paragraph."""
    if not claims:
        return ""
    # Already in paragraph form — just join with proper punctuation
    result = claims[0]
    for c in claims[1:]:
        if result.endswith("。") or result.endswith("；"):
            result += c
        else:
            result += "。" + c
    if not result.endswith("。"):
        result += "。"
    return result


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------

def clean_reference(llm: ChatOpenAI, user_input: str, reference: str) -> dict:
    """Decompose reference claims, filter irrelevant ones, return result."""
    messages = [
        ("system", CLEANING_SYSTEM_PROMPT),
        ("human", _build_user_message(user_input, reference)),
    ]
    response = llm.invoke(messages)
    claims = _parse_claims(response.content)

    relevant = [c for c in claims if c["verdict"] == "relevant"]
    irrelevant = [c for c in claims if c["verdict"] != "relevant"]

    cleaned = _join_claims([c["claim"] for c in relevant])

    return {
        "original": reference,
        "cleaned": cleaned,
        "claims": claims,
        "relevant_count": len(relevant),
        "irrelevant_count": len(irrelevant),
    }


# ---------------------------------------------------------------------------
# CSV I/O
# ---------------------------------------------------------------------------

def read_csv(csv_path: Path) -> list[dict]:
    with open(csv_path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(rows: list[dict], csv_path: Path, fieldnames: list[str]) -> None:
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Clean reference claims in a Ragas dataset")
    parser.add_argument(
        "--input", default="knowledge_base/agentic_rag_multihop.csv",
        help="Input CSV path",
    )
    parser.add_argument(
        "--output", default="knowledge_base/agentic_rag_multihop_cleaned.csv",
        help="Output CSV path",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"Error: input file not found: {input_path}")
        sys.exit(1)

    print(f"Loading dataset: {input_path}")
    rows = read_csv(input_path)
    if args.limit > 0:
        rows = rows[: args.limit]
    print(f"  {len(rows)} rows")

    print("Building LLM...")
    llm = _build_llm()
    print(f"  Model: {os.environ.get('DEEPSEEK_PRO_MODEL', 'deepseek-v4-pro')}")

    print("\nCleaning references...")
    total_relevant = 0
    total_irrelevant = 0
    changed = 0

    for i, row in enumerate(rows):
        user_input = row.get("user_input", "").strip()
        reference = row.get("reference", "").strip()

        if not reference:
            print(f"  [{i+1}/{len(rows)}] SKIP: empty reference")
            continue

        try:
            result = clean_reference(llm, user_input, reference)
        except Exception as e:
            print(f"  [{i+1}/{len(rows)}] ERROR: {e}")
            continue

        total_relevant += result["relevant_count"]
        total_irrelevant += result["irrelevant_count"]

        if result["cleaned"] and result["cleaned"] != reference:
            changed += 1

        row["reference"] = result["cleaned"] if result["cleaned"] else reference

        dropped = result["irrelevant_count"]
        status = f"kept={result['relevant_count']}, dropped={dropped}"
        if dropped > 0:
            preview = " | ".join(
                c["claim"][:50] for c in result["claims"] if c["verdict"] != "relevant"
            )[:3]
            status += f"  ✂ {preview}"
        print(f"  [{i+1}/{len(rows)}] {status}")

    total = total_relevant + total_irrelevant
    pct = total_irrelevant / total * 100 if total > 0 else 0
    print(f"\n{'='*60}")
    print(f"Summary:")
    print(f"  Rows:              {len(rows)}")
    print(f"  Rows changed:      {changed}")
    print(f"  Claims total:      {total}")
    print(f"  Claims relevant:   {total_relevant}")
    print(f"  Claims irrelevant: {total_irrelevant} ({pct:.1f}%)")
    print(f"{'='*60}")

    if args.dry_run:
        print("\nDry run — no output written.")
        return

    output_path = Path(args.output)
    write_csv(rows, output_path, list(rows[0].keys()))
    print(f"\nCleaned dataset written to: {output_path}")


if __name__ == "__main__":
    main()

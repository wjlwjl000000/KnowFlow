"""Test low RCR examples via /api/ask + SSE. Fixed timeout for long agentic runs."""
import json
import socket
import time
import urllib.request
import urllib.error

API_BASE = "http://localhost:8000"

TEST_CASES = [
    {
        "label": "LOW_0400_faith100",
        "desc": "RCR=0.400 faith=1.000 — high faith, claims lost",
        "question": "我是一名现场实施工程师，在客户现场需要临时查看客户数据来排查问题。请问AI助手能否帮我申请生产系统权限？在授权过程中，我应该注意哪些事项？",
    },
    {
        "label": "LOW_0400_worst",
        "desc": "RCR=0.400 faith=0.689 — worst, format issues",
        "question": "我是实施工程师，今天发现我的账号存在异常登录，我已修改密码并提交了安全事件工单。现在我需要在客户现场临时访问客户的真实数据来排查问题，后续还需要将部分数据导出带回公司分析。同时，我考虑是否可以使用外部AI工具来协助分析这些数据？请问我需要注意哪些流程和限制？",
    },
    {
        "label": "LOW_0435_format",
        "desc": "RCR=0.435 faith=0.950 — HTML/markdown leakage",
        "question": "我是实施工程师，目前在客户现场排查一个紧急故障，需要临时查看客户真实数据。问题解决后，我打算将部分客户日志片段（可能包含联系人手机号和个人信息）导出到公司内部用于后续分析，同时我还想把这些数据上传到一个未经过公司安全审批的外部AI工具进行模式识别。此外，我需要报销这次出差的费用。请问我该如何正确处理数据导出和报销的混合请求？在操作过程中，我需要关注哪些数据安全规范和流程要点？",
    },
    {
        "label": "HIGH_1000_baseline",
        "desc": "RCR=1.000 faith=1.000 — perfect score",
        "question": "我即将离职，需要准备业务资料交接清单和客户现场支持过程的复盘总结。请问AI助手在这两个任务中能如何协助？在使用AI助手时，我需要遵循哪些信息安全规范？",
    },
]


def post_ask(question: str) -> str:
    payload = {"question": question, "mode": "agentic_rag"}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{API_BASE}/api/ask",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))["request_id"]


def stream_events(request_id: str, total_timeout: float = 300.0):
    """Stream SSE events. Uses socket timeout for robustness."""
    req = urllib.request.Request(f"{API_BASE}/api/ask/{request_id}/events")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=300) as resp:
        # Set a long socket timeout
        try:
            resp.fp.raw._sock.settimeout(300)
        except Exception:
            pass
        buffer = b""
        while time.time() - t0 < total_timeout:
            try:
                chunk = resp.read(4096)
            except socket.timeout:
                continue
            except Exception:
                break
            if not chunk:
                break
            buffer += chunk
            while b"\n\n" in buffer:
                block, buffer = buffer.split(b"\n\n", 1)
                text = block.decode("utf-8", errors="replace").strip()
                ev = dt = ""
                for line in text.split("\n"):
                    if line.startswith("event: "): ev = line[7:].strip()
                    elif line.startswith("data: "): dt = line[6:].strip()
                if ev and dt:
                    try:
                        data = json.loads(dt)
                        yield (ev, data)
                    except json.JSONDecodeError:
                        pass


def test_one(tc: dict) -> dict:
    label = tc["label"]
    question = tc["question"]
    print(f"\n{'='*80}")
    print(f"TEST: {label}")
    print(f"DESC: {tc['desc']}")
    print(f"Q:     {question[:120]}...")
    print(f"{'='*80}")

    try:
        rid = post_ask(question)
    except Exception as e:
        print(f"  POST FAIL: {e}")
        return {"label": label, "ok": False, "error": str(e)}

    print(f"  Request ID: {rid}")
    t0 = time.time()
    result = {"label": label, "request_id": rid}

    for ev, data in stream_events(rid):
        elapsed = time.time() - t0
        if ev == "status":
            print(f"  [{elapsed:.0f}s] STATUS: {data.get('stage')}")
        elif ev == "result":
            answer = data.get("answer", "")
            unasw = data.get("unanswerable", "")
            latency = data.get("latency_ms", 0) / 1000
            print(f"  [{elapsed:.0f}s] RESULT  agent_latency={latency:.1f}s")
            print(f"  ANSWER ({len(answer)} chars):")
            print(f"  ----")
            print(f"  {answer[:1500]}")
            print(f"  ----")
            if unasw:
                print(f"  UNANSWERABLE: {unasw[:500]}")
            result["ok"] = True
            result["answer"] = answer
            result["answer_len"] = len(answer)
            result["unanswerable"] = unasw
        elif ev == "error":
            msg = data.get("message", "?")
            print(f"  [{elapsed:.0f}s] ERROR: {msg[:500]}")
            result["ok"] = False
            result["error"] = msg
        elif ev == "trace":
            trace_url = data.get("trace_url", "")
            if trace_url:
                print(f"  [{elapsed:.0f}s] TRACE: {trace_url}")
                result["trace_url"] = trace_url

    total_t = time.time() - t0
    print(f"  Total time: {total_t:.0f}s")
    return result


if __name__ == "__main__":
    results = []
    for tc in TEST_CASES:
        r = test_one(tc)
        results.append(r)
        time.sleep(2)

    print("\n\n" + "="*80)
    print("RESULTS SUMMARY")
    print("="*80)
    for r in results:
        ok = "OK" if r.get("ok") else "FAIL"
        label = r.get("label", "?")
        ans_len = r.get("answer_len", 0)
        trace = r.get("trace_url", "")
        print(f"  [{ok}] {label:25s}  {ans_len:>5} chars  req={r.get('request_id','?')}")
        if trace:
            print(f"       TRACE: {trace}")

    print("\n\nTo analyze traces, open Phoenix: http://localhost:6006")
    print("Search for the request_ids in Tracing tab (project: knowflow-v1)")
    for r in results:
        if r.get("request_id"):
            print(f"  {r['label']}: {r['request_id']}")

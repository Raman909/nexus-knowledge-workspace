"""End-to-end API smoke test for the Intelligence Workspace backend.

Run (with the backend already up on :8000):

    C:\\Users\\raman\\iw-venv\\Scripts\\python.exe test_api.py
    # or against another base:
    C:\\Users\\raman\\iw-venv\\Scripts\\python.exe test_api.py http://127.0.0.1:8000

It exercises every endpoint + a browser-style CORS preflight, prints PASS/FAIL/WARN
for each, and exits non-zero if any hard check fails. Research is best-effort
(it hits the live web + LLM and can be slow / rate-limited) so it only WARNs.
"""

import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
ORIGIN = "http://localhost:5174"

passed = failed = warned = 0


def p(status, name, detail=""):
    global passed, failed, warned
    mark = {"PASS": "PASS", "FAIL": "FAIL", "WARN": "WARN"}[status]
    if status == "PASS":
        passed += 1
    elif status == "FAIL":
        failed += 1
    else:
        warned += 1
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def main():
    print(f"Testing {BASE}\n" + "=" * 60)
    c = httpx.Client(base_url=BASE, timeout=120)

    # 1. health
    try:
        r = c.get("/health")
        llm = r.json().get("llm", {})
        ok = r.status_code == 200 and "provider" in llm
        p("PASS" if ok else "FAIL", "GET /health",
          f"provider={llm.get('provider')} model={llm.get('model')} status={llm.get('status')}")
    except Exception as e:
        p("FAIL", "GET /health", str(e)[:120])

    # 2. CORS preflight (browser OPTIONS)
    try:
        r = c.request("OPTIONS", "/api/chat", headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        allow = r.headers.get("access-control-allow-origin")
        ok = r.status_code in (200, 204) and allow is not None
        p("PASS" if ok else "FAIL", "OPTIONS /api/chat (CORS preflight)",
          f"status={r.status_code} allow-origin={allow}")
    except Exception as e:
        p("FAIL", "OPTIONS /api/chat (CORS preflight)", str(e)[:120])

    # 3. graph (initial)
    try:
        r = c.get("/api/graph")
        d = r.json()
        ok = r.status_code == 200 and "nodes" in d and "edges" in d
        p("PASS" if ok else "FAIL", "GET /api/graph", f"{len(d.get('nodes', []))} nodes")
    except Exception as e:
        p("FAIL", "GET /api/graph", str(e)[:120])

    # 4. upload (content) — live LLM extraction
    try:
        text = ("Photosynthesis is the process by which green plants use sunlight to "
                "synthesize foods from carbon dioxide and water. It generally involves "
                "the green pigment chlorophyll and generates oxygen as a byproduct. It "
                "occurs in the chloroplasts of plant cells, primarily in the leaves.")
        r = c.post("/api/upload", json={"file_type": "note", "content": text})
        d = r.json()
        ok = r.status_code == 200 and "nodes_added" in d
        p("PASS" if ok else "FAIL", "POST /api/upload",
          f"added={d.get('nodes_added')} updated={d.get('nodes_updated')}")
    except Exception as e:
        p("FAIL", "POST /api/upload", str(e)[:160])

    # 5. graph (after upload) + pick a node id
    node_id = None
    try:
        r = c.get("/api/graph")
        nodes = r.json().get("nodes", [])
        node_id = nodes[0]["id"] if nodes else None
        p("PASS" if nodes else "WARN", "GET /api/graph (after upload)", f"{len(nodes)} nodes")
    except Exception as e:
        p("FAIL", "GET /api/graph (after upload)", str(e)[:120])

    # 6. graph/node/{id}
    if node_id:
        try:
            r = c.get(f"/api/graph/node/{node_id}")
            d = r.json()
            ok = r.status_code == 200 and "node" in d and "lineage" in d
            p("PASS" if ok else "FAIL", "GET /api/graph/node/{id}",
              f"neighbors={len(d.get('neighbors', []))}")
        except Exception as e:
            p("FAIL", "GET /api/graph/node/{id}", str(e)[:120])
    else:
        p("WARN", "GET /api/graph/node/{id}", "no node to test")

    # 7. contradictions
    try:
        r = c.get("/api/graph/contradictions")
        ok = r.status_code == 200 and "contradictions" in r.json()
        p("PASS" if ok else "FAIL", "GET /api/graph/contradictions",
          f"{len(r.json().get('contradictions', []))} found")
    except Exception as e:
        p("FAIL", "GET /api/graph/contradictions", str(e)[:120])

    # 8. memory
    try:
        r = c.get("/api/memory")
        ok = r.status_code == 200 and "learning_count" in r.json()
        p("PASS" if ok else "FAIL", "GET /api/memory",
          f"learnings={r.json().get('learning_count')}")
    except Exception as e:
        p("FAIL", "GET /api/memory", str(e)[:120])

    # 9. chat — live LLM grounded answer
    response_id = None
    try:
        r = c.post("/api/chat", json={"message": "What does photosynthesis produce?",
                                      "session_id": "test"})
        d = r.json()
        response_id = d.get("response_id")
        ok = r.status_code == 200 and d.get("response")
        p("PASS" if ok else "FAIL", "POST /api/chat",
          f"conf={d.get('confidence')} used={len(d.get('knowledge_used', []))} "
          f"rid={'yes' if response_id else 'none'}")
    except Exception as e:
        p("FAIL", "POST /api/chat", str(e)[:160])

    # 10. trace
    if response_id:
        try:
            r = c.get(f"/api/knowledge/trace/{response_id}")
            ok = r.status_code == 200 and "knowledge_nodes" in r.json()
            p("PASS" if ok else "FAIL", "GET /api/knowledge/trace/{id}",
              f"nodes={len(r.json().get('knowledge_nodes', []))}")
        except Exception as e:
            p("FAIL", "GET /api/knowledge/trace/{id}", str(e)[:120])
    else:
        p("WARN", "GET /api/knowledge/trace/{id}", "no response_id (chat empty-guard or failed)")

    # 11. research — best effort (live web + LLM, can be slow)
    try:
        r = c.post("/api/research", json={"topic": "history of the printing press"})
        job_id = r.json().get("job_id")
        if not job_id:
            p("FAIL", "POST /api/research", "no job_id")
        else:
            p("PASS", "POST /api/research", f"job_id={job_id[:8]}")
            done, state = False, ""
            for _ in range(40):  # up to ~120s
                time.sleep(3)
                s = c.get("/api/research/status", params={"job_id": job_id}).json()
                state = s.get("state")
                if s.get("done"):
                    done = True
                    break
            if done and state == "completed":
                p("PASS", "GET /api/research/status (poll)", "completed")
                rr = c.get("/api/research/results", params={"topic": "history of the printing press"})
                p("PASS" if rr.status_code == 200 else "FAIL", "GET /api/research/results",
                  f"summary_len={len(rr.json().get('executive_summary', '')) if rr.status_code==200 else 'n/a'}")
            else:
                p("WARN", "GET /api/research/status (poll)",
                  f"state={state} (slow/rate-limited; not a hard failure)")
    except Exception as e:
        p("WARN", "POST /api/research", str(e)[:160])

    print("=" * 60)
    print(f"RESULT: {passed} passed, {failed} failed, {warned} warnings")
    c.close()
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

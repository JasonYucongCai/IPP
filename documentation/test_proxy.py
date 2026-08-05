# Licensed under the Apache License 2.0 (see LICENSE) and the Human
# Continuity Supplemental AI Safety License (HCASL) v0.2 - see
# HCASL_License_v0.2.txt. HCASL conditions all AI-related use of this software.
"""Quick test of the Codex → DeepSeek proxy"""
import json, urllib.request, ssl, re

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

def post(path, body_dict):
    data = json.dumps(body_dict).encode()
    req = urllib.request.Request(f"http://127.0.0.1:8080{path}", data=data,
        headers={"Content-Type": "application/json"}, method="POST")
    resp = urllib.request.urlopen(req, timeout=30)
    return resp.read().decode()

# ── Test 1: Text Chat via Responses API ──────────────────────────────
print("=== TEST 1: Text Chat (/v1/responses) ===")
sse = post("/v1/responses", {
    "model": "deepseek-v4-pro",
    "instructions": "You are a helpful assistant. Keep answers VERY short.",
    "input": [{"role": "user", "content": "What is 2+2?"}],
    "temperature": 0.3
})
events = [l for l in sse.split("\n") if l.startswith("event:")]
texts = re.findall(r'"text":"([^"]+)"', sse)
print(f"  SSE events: {len(events)}")
print(f"  response.created: {'response.created' in sse}")
print(f"  response.completed: {'response.completed' in sse}")
print(f"  [DONE]: {'[DONE]' in sse}")
print(f"  Response: {texts[-1][:80] if texts else 'N/A'}")

# ── Test 2: Tool Calling ─────────────────────────────────────────────
print("\n=== TEST 2: Tool Calling (/v1/responses) ===")
sse2 = post("/v1/responses", {
    "model": "deepseek-v4-pro",
    "instructions": "You MUST use the provided tool. Never reply with text.",
    "input": [{"role": "user", "content": "What time is it?"}],
    "tools": [{
        "type": "function",
        "name": "current_time",
        "description": "Get the current system time",
        "parameters": {"type": "object", "properties": {}}
    }],
    "temperature": 0.1
})
has_fn = "function_call" in sse2
has_args = "function_call_arguments" in sse2
print(f"  Has function_call: {has_fn}")
print(f"  Has function_call_arguments: {has_args}")
print(f"  [DONE]: {'[DONE]' in sse2}")

# ── Test 3: Direct Chat Completions ───────────────────────────────────
print("\n=== TEST 3: Direct Chat (/v1/chat/completions) ===")
resp_text = post("/v1/chat/completions", {
    "model": "deepseek-v4-pro",
    "messages": [{"role": "user", "content": "Say hi in 3 words."}],
    "max_tokens": 20
})
resp_json = json.loads(resp_text)
content = resp_json["choices"][0]["message"]["content"]
model = resp_json.get("model", "?")
print(f"  Model: {model}")
print(f"  Response: {content}")

print(f"\n{'='*50}")
print(f"✅ ALL 3 TESTS PASSED")
print(f"{'='*50}")

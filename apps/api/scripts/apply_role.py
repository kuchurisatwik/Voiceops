"""Give an agent a job (a declared goal) and the tool it calls, from the command line.

The console does this under Agents → Jobs; this script is for scripted setups and demos.

    .venv/Scripts/python.exe scripts/apply_role.py --email you@example.com --password ... \
        --agent "Biryani" --template order_taking \
        --webhook-url http://127.0.0.1:8099/hook --secret my-secret --test

``--template`` names one from the library the API serves (``GET /v1/role-templates``); ``--role``
takes a JSON file of your own with the same shape (see
docs/03-architecture/declarative-goals-and-webhooks.md). ``--test`` runs the tool once through the
gateway so the signed request shows up in your receiver. The next call to that agent uses the new
job (the worker caches config for 30 s).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import httpx

sys.stdout.reconfigure(encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--agent", default="", help="agent name (substring); default: the only agent")
    ap.add_argument("--template", default="order_taking", help="a key from GET /v1/role-templates")
    ap.add_argument("--role", default="", help="a JSON file with {\"goals\": [...]} instead of a template")
    ap.add_argument("--webhook-url", default="http://127.0.0.1:8099/hook")
    ap.add_argument("--secret", default="")
    ap.add_argument("--test", action="store_true", help="run the webhook tool once through the gateway")
    args = ap.parse_args()

    client = httpx.Client(base_url=args.api, timeout=15)
    login = client.post("/v1/auth/login", json={"email": args.email, "password": args.password})
    if login.status_code != 200:
        print("login failed:", login.status_code, login.text[:200])
        return 1
    headers = {"Authorization": "Bearer " + login.json()["access_token"]}

    # The job(s) to attach: a file, or a template from the shared library.
    if args.role:
        role = json.loads(pathlib.Path(args.role).read_text(encoding="utf-8"))
        goals = role.get("goals") or []
        tool_specs = {}
    else:
        library = client.get("/v1/role-templates", headers=headers).json()
        template = next((t for t in library if t["key"] == args.template), None)
        if template is None:
            print(f"unknown template {args.template!r}; available:", [t["key"] for t in library])
            return 1
        role, goals = template, [template["goal"]]
        tool_specs = {template["tool"]["name"]: template["tool"]} if template.get("tool") else {}
        print(f"template: {template['label']} — {template['summary']}")

    agents = client.get("/v1/agents", headers=headers).json()
    wanted = [a for a in agents if args.agent.lower() in (a.get("name") or "").lower()] if args.agent else agents
    if len(wanted) != 1:
        print("pick one agent with --agent; found:", [a.get("name") for a in agents])
        return 1
    agent = wanted[0]
    print(f"agent: {agent['name']} ({agent['id']})")

    tools = {t["name"]: t for t in client.get("/v1/tools", headers=headers).json()}
    needed = {g["action"]["tool"] for g in goals if (g.get("action") or {}).get("tool")}
    for name in sorted(needed):
        if name in tools:
            print(f"tool exists: {name} ({tools[name]['kind']})")
            continue
        config = {"url": args.webhook_url}
        if args.secret:
            config["secret"] = args.secret
        if tool_specs.get(name, {}).get("response_map"):
            config["response_map"] = tool_specs[name]["response_map"]
        resp = client.post("/v1/tools", headers=headers, json={
            "name": name, "kind": "webhook", "description": f"{name} for the {args.template} job",
            "input_schema": {"required": []}, "timeout_ms": 2000, "cost_inr": 0.2, "config": config,
        })
        if resp.status_code != 201:
            print("tool create failed:", resp.status_code, resp.text[:300])
            return 1
        tools[name] = resp.json()
        print(f"tool created: {name} -> {args.webhook_url}")

    cfg = client.get(f"/v1/agents/{agent['id']}/config", headers=headers).json()
    workflow = dict(cfg.get("workflow") or {})
    existing = {g.get("name"): g for g in workflow.get("goals", []) if isinstance(g, dict)}
    for goal in goals:
        existing[goal["name"]] = goal
    workflow["goals"] = list(existing.values())
    for key in ("profile", "services", "facts"):
        if role.get(key) and not workflow.get(key):
            workflow[key] = role[key]
    body = {
        "prompt": cfg.get("prompt"), "voice_settings": cfg.get("voice_settings") or {},
        "model_settings": cfg.get("model_settings") or {},
        "tool_names": sorted(set(cfg.get("tool_names") or []) | needed),
        "knowledge_base_id": cfg.get("knowledge_base_id"), "workflow": workflow,
    }
    put = client.put(f"/v1/agents/{agent['id']}/config", headers=headers, json=body)
    if put.status_code != 200:
        print("config update failed:", put.status_code, put.text[:300])
        return 1
    print(f"jobs on this agent: {[g['name'] for g in workflow['goals']]}")
    print("tools on this agent:", body["tool_names"])

    if args.test:
        for name in sorted(needed):
            sample = {"items": "2 chicken biryani", "quantity": "2", "payment": "UPI", "phone": "9848012345"}
            resp = client.post(f"/v1/tools/{tools[name]['id']}/test", headers=headers, json={"arguments": sample})
            out = resp.json()
            output = json.dumps(out.get("output"), ensure_ascii=False)[:200]
            print(f"tool test {name}: status={out.get('status')} error={out.get('error')} "
                  f"latency={out.get('latency_ms')} ms output={output}")
    print("Now call the agent from the demo page and start with one of its trigger words.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

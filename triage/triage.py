#!/usr/bin/env python3
"""LLM triage assistant: asks a language model what is broken, using ONLY collected evidence.

The model sees the design intent (topology/netlab.yml), the validator's failing checks,
and raw command output gathered from every router: OSPF state, BGP sessions, running
configs, interface state, link probes. It never sees the diagnoser's conclusion or the
injector's ground truth. It must answer in JSON and quote the lines it relied on, so
every answer can be checked against the evidence it was given.

Usage:
  python3 triage/triage.py --live                          triage the network right now
  python3 triage/triage.py --bundle EVIDENCE.json          triage a saved incident
  options: --provider ollama|gemini  --model NAME  --think  --show-prompt
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "validate"), str(ROOT / "diagnose")]
import validate as V  # noqa: E402
import diagnose as D  # noqa: E402  only for the probe list and live evidence collection

TOPOLOGY = ROOT / "topology" / "netlab.yml"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://192.168.64.1:11434")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

FAULT_TYPES = {
    "ospf-area-mismatch": "router:interface on the misconfigured side",
    "ospf-hello-mismatch": "router:interface on the misconfigured side",
    "ospf-mtu-mismatch": "router:interface on the misconfigured side",
    "ospf-network-type-mismatch": "router:interface on the misconfigured side",
    "ospf-auth-mismatch": "router:interface on the misconfigured side",
    "ospf-duplicate-router-id": "router whose OSPF router ID is wrong",
    "bgp-wrong-remote-as": "router>neighbor_ip on the misconfigured side",
    "bgp-filter-block": "router:prefix-list-name containing the bad entry",
    "link-down": "router:interface that is administratively down",
    "link-latency": "router:interface at either end of the slow link",
    "link-loss": "router:interface at either end of the lossy link",
    "ldp-disabled": "router:interface where LDP is missing",
}

SYSTEM = """You are a network operations triage assistant for a lab network.
Exactly one fault has been injected. Work out which fault it is and where it is.

Rules:
- Use ONLY the evidence in the user message: the design intent and the command output
  collected from the devices. Do not invent facts that are not in the evidence.
- Compare what the devices show with the design intent; the fault is a deviation from it.
- Method: 1) read the failing checks; 2) note which routers and links they involve;
  3) compare those routers' command output and running-config with the design intent;
  4) choose the single deviation that explains all the symptoms.
- Quote the evidence you relied on: copy each line exactly as it appears.

Fault types and how to write the location:
{types}
If the evidence does not support a conclusion, use fault "unknown".

Reply with one JSON object and nothing else:
{{"fault": "<fault type or unknown>", "location": "<location>",
  "evidence": ["<line copied exactly from the evidence>", ...],
  "explanation": "<two or three sentences: what is wrong and why it causes the symptoms>"}}"""


# ------------------------------------------------------------------ evidence -> prompt
def build_evidence(raw, symptoms, topo, topo_text):
    """Turn collected command output into a compact text the model reads."""
    out = ["## Validator: failing checks (symptoms). Start here: they show what is broken."]
    out += symptoms or ["(none)"]
    out += ["", "## Design intent: topology/netlab.yml", topo_text.strip()]
    for name, r in topo.routers.items():
        out += ["", f"## Router {name}"]
        if f"{name}|ospf" in raw:
            lines = raw[f"{name}|ospf"].strip().splitlines()[:2]
            out += ["$ show ip ospf  (first lines)"] + [l.strip() for l in lines]
        if f"{name}|ospf_nbr" in raw:
            out += ["$ show ip ospf neighbor"] + [l for l in raw[f"{name}|ospf_nbr"].splitlines() if l.strip()]
        for key, title in (("isis", "show isis neighbor"), ("ldp", "show mpls ldp neighbor"),
                           ("bfd", "show bfd peers brief")):
            if f"{name}|{key}" in raw:
                out += [f"$ {title}"] + [l for l in raw[f"{name}|{key}"].splitlines() if l.strip()]
        if f"{name}|bgp" in raw:
            peers = (V.parse_json(raw[f"{name}|bgp"]) or {}).get("ipv4Unicast", {}).get("peers", {})
            out.append("$ show bgp summary")
            out += [f"neighbor {ip} remote-as {p.get('remoteAs', '?')} state {p.get('state', '?')} "
                    f"prefixes-received {p.get('pfxRcd', 0)}" for ip, p in peers.items()] or ["(no BGP peers shown)"]
        if f"{name}|link" in raw:
            out.append("$ ip link show")
            for link in V.parse_json(raw[f"{name}|link"]) or []:
                if link.get("ifname") not in ("lo", "eth0"):
                    out.append(f"{link.get('ifname')}: mtu {link.get('mtu')} state {link.get('operstate')} "
                               f"flags {','.join(link.get('flags', []))}")
        if f"{name}|config" in raw:
            out.append("$ show running-config")
            out += [l for l in raw[f"{name}|config"].splitlines()
                    if l.strip() and l.strip() != "!" and not l.startswith(("frr version", "frr defaults"))]
    out += ["", "## Link probes: 20 pings across each cabled link"]
    probes = D.align_probes(topo, raw)  # label each probe by its real target (troubleshooting log, entry 17)
    for idx, pr in enumerate(D.probe_pairs(topo)):
        text = probes.get(f"probe|{idx}", "")
        replies = re.search(r"REPLIES (\d+)", text)
        rtt = re.search(r"min/avg/max = (\S+)", text)
        out.append(f"{pr['from']}:{pr['ifname']} -> {pr['to']}:{pr['to_if']} ({pr['ip']}): "
                   f"{replies.group(1) if replies else 0}/{D.PROBES} replies"
                   + (f", rtt min/avg/max {rtt.group(1)} ms" if rtt else ""))
    return "\n".join(out)


def messages_for(evidence):
    types = "\n".join(f"- {t}: location = {fmt}" for t, fmt in FAULT_TYPES.items())
    return [{"role": "system", "content": SYSTEM.format(types=types)},
            {"role": "user", "content": evidence}]


# ------------------------------------------------------------------ calling a model
def post(url, body, headers, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def ask(messages, provider, model, think=False):
    """Send the conversation to the model; return (reply text, seconds taken)."""
    start = time.time()
    if provider == "ollama":
        body = {"model": model, "messages": messages, "stream": False, "format": "json", "think": think,
                "options": {"temperature": 0, "num_ctx": 24576}}
        reply = post(f"{OLLAMA_URL}/api/chat", body, {})["message"]["content"]
    elif provider == "gemini":
        key = os.environ.get("GEMINI_API_KEY")
        if not key:
            sys.exit("GEMINI_API_KEY is not set (source ~/.netlab-secrets)")
        body = {"model": model, "messages": messages, "temperature": 0}
        # Every attempt, even a failed one, counts against the daily request limit, so retry only
        # twice, with long waits; if the model is still overloaded, stop and resume later.
        for attempt in range(3):
            try:
                reply = post(GEMINI_URL, body, {"Authorization": f"Bearer {key}"})["choices"][0]["message"]["content"]
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 503) or attempt == 2:
                    raise RuntimeError(f"Gemini HTTP {e.code}: {e.read()[:300]!r}")
                print(f"   Gemini said HTTP {e.code}; waiting {90 * (attempt + 1)} s (attempt {attempt + 1} of 3)",
                      flush=True)
                time.sleep(90 * (attempt + 1))
    else:
        sys.exit(f"unknown provider {provider}")
    return reply, time.time() - start


def parse_answer(text):
    """The model's JSON answer; tolerant of code fences or text around the object."""
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        ans = json.loads(m.group(0)) if m else {}
    except ValueError:
        ans = {}
    return {"fault": str(ans.get("fault", "unparseable")).strip(), "location": str(ans.get("location", "")).strip(),
            "evidence": [str(e) for e in ans.get("evidence", []) if isinstance(e, (str, int, float))],
            "explanation": str(ans.get("explanation", ""))}


def grounding(quotes, evidence):
    """Share of quoted lines that really appear in the evidence (whitespace-insensitive)."""
    norm = " ".join(evidence.split())
    found = [q for q in quotes if q.strip() and " ".join(q.split()) in norm]
    return len(found), len([q for q in quotes if q.strip()])


def triage(raw, symptoms, provider, model, think=False):
    topo_text = TOPOLOGY.read_text()
    topo = V.Topology(yaml.safe_load(topo_text))
    evidence = build_evidence(raw, symptoms, topo, topo_text)
    reply, seconds = ask(messages_for(evidence), provider, model, think)
    ans = parse_answer(reply)
    ans["grounded"], ans["quotes"] = grounding(ans["evidence"], evidence)
    ans["seconds"], ans["raw_reply"] = round(seconds, 1), reply
    return ans, evidence


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--live", action="store_true", help="collect evidence from the running lab now")
    src.add_argument("--bundle", help="an evidence bundle saved by diagnose.py --save")
    ap.add_argument("--provider", default="ollama", choices=["ollama", "gemini"])
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--think", action="store_true", help="let a reasoning model think first (slower)")
    ap.add_argument("--show-prompt", action="store_true", help="print the evidence text and stop")
    args = ap.parse_args()

    if args.live:
        topo = V.Topology(yaml.safe_load(TOPOLOGY.read_text()))
        expect = yaml.safe_load((ROOT / "validate" / "expectations.yml").read_text())
        result, raw = D.diagnose(topo, expect)
    else:
        bundle = json.loads(Path(args.bundle).read_text())
        result, raw = bundle["result"], bundle["raw"]
    if args.show_prompt:
        topo_text = TOPOLOGY.read_text()
        ev = build_evidence(raw, result["symptoms"], V.Topology(yaml.safe_load(topo_text)), topo_text)
        print(ev)
        print(f"\n[{len(ev)} characters, roughly {len(ev) // 4} tokens]")
        return
    ans, _ = triage(raw, result["symptoms"], args.provider, args.model, args.think)
    print(f"Fault:    {ans['fault']}\nLocation: {ans['location']}\nWhy:      {ans['explanation']}")
    for q in ans["evidence"]:
        print(f"  quoted: {q}")
    print(f"({ans['grounded']}/{ans['quotes']} quotes found verbatim in the evidence; {ans['seconds']} s)")


if __name__ == "__main__":
    main()

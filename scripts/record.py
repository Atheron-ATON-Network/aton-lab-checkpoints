#!/usr/bin/env python3
"""Records Atheron Lab (chain 28667) finality checkpoints into this repo.

Reads aton_status from the Lab's public RPC and appends the newest CERTIFIED checkpoint (finalized: height, id, epoch,
chainIndex, blockTime, anchored, mode) to checkpoints/28667/<UTC day>.jsonl, once, and writes it to latest.json too.
Refused, nothing written: another chain id, another finality genesis, a checkpoint not in mode 'verify' or not anchored.
A checkpoint at or below the last recorded height is not written again. Standard library only; no secret is read.
  python3 scripts/record.py [repo dir]        (RPC: env ATON_LAB_RPC, default https://rpc-lab.aton-chain.com/public)
"""
import datetime, json, os, sys, urllib.request

CHAIN_ID = 28667
GENESIS = "0x26ccba764189b6c3764f13671fd6824e13e5d34c3faac54e801c99746a4822f2"
RPC = os.environ.get("ATON_LAB_RPC", "https://rpc-lab.aton-chain.com/public")
FIELDS = ("height", "id", "epoch", "chainIndex", "blockTime", "anchored", "mode")

def fetch():
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "aton_status", "params": []}).encode()
    req = urllib.request.Request(RPC, data=body, headers={"content-type": "application/json", "user-agent": "aton-lab-checkpoints"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["result"]

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def run(repo, fetch=fetch, now=now, out=sys.stdout):
    s = fetch()
    f = s.get("finalized") or {}
    why = None
    if s.get("chainId") != CHAIN_ID: why = "chain id %r, not %d" % (s.get("chainId"), CHAIN_ID)
    elif s.get("finalityGenesis") != GENESIS: why = "finality genesis %r, not 28667's" % s.get("finalityGenesis")
    elif f.get("mode") != "verify" or f.get("anchored") is not True: why = "the finalized checkpoint is not verify and anchored"
    elif not isinstance(f.get("height"), int) or not str(f.get("id", "")).startswith("0x"): why = "no certified checkpoint in the answer"
    if why:
        print("STOP: " + why + "; nothing written", file=out)
        return 2
    d = os.path.join(repo, "checkpoints", str(CHAIN_ID))
    os.makedirs(d, exist_ok=True)
    latest = os.path.join(d, "latest.json")
    last = -1
    if os.path.exists(latest):
        with open(latest) as fh:
            last = json.load(fh)["height"]
    if f["height"] <= last:
        print("checkpoint %d is not newer than the recorded %d (older or the same): nothing written" % (f["height"], last), file=out)
        return 0
    rec = {k: f[k] for k in FIELDS if k in f}
    rec.update({"chainId": CHAIN_ID, "tip": s.get("height"), "read_at": now(), "rpc": RPC})
    line = json.dumps(rec, sort_keys=True)
    with open(os.path.join(d, rec["read_at"][:10] + ".jsonl"), "a") as o:
        o.write(line + "\n")
    with open(latest + ".new", "w") as o:
        o.write(line + "\n")
    os.replace(latest + ".new", latest)
    print("recorded checkpoint %d (chain index %s, epoch %s)" % (rec["height"], rec.get("chainIndex"), rec.get("epoch")), file=out)
    return 0

if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..")))

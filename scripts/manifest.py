#!/usr/bin/env python3
"""The Lab's (28667) bootstrap manifest: an INDEX of the R39 snapshot packages, each with the two anchor receipts of the
certified checkpoint it reproduces.

Inputs: the publisher's package list (one JSON line per package it published, R39 section 2: height, kind full|delta,
sha256, bytes, IPFS cid, the handoff-entries file's sha256 and cid (R39 4a), the certified checkpoint the package's state
reproduces {height, id, state_root, epoch}, and for a delta its base_height) and this repo's checkpoint lines
(checkpoints/28667/*.jsonl + receipts.jsonl) for each checkpoint's notary_tx, base_anchor_tx, base_block and aton_receipt_tx.
Output: manifests/28667/bootstrap.json (every package, newest first) and manifests/28667/<height>.json (each package).
The manifest needs no key: a node trusts nothing in it. It checks each digest against the on-chain anchor and its
resulting state root against the certified checkpoint (R39 RX1). Refused, nothing written: a malformed package line,
heights not rising, a delta whose base is not listed, a checkpoint id that differs from this repo's record of it.
  python3 scripts/manifest.py <repo dir> <packages.jsonl>
"""
import datetime, glob, json, os, re, sys

CHAIN_ID = 28667
HEX64 = re.compile(r"[0-9a-f]{64}")
CID = re.compile(r"b[a-z2-7]{58,}")  # CIDv1, base32 lower ('bafy...')
PLACEHOLDERS = ("pending", "not anchored yet")
RECEIPTS = ("notary_tx", "base_anchor_tx", "base_block", "aton_receipt_tx", "monad_anchor_tx", "monad_block")  # v6.6: the third, AtonAnchorReceipt on 28667

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _checkpoints(repo):
    """height -> {id, receipts}, from the day files, then receipts.jsonl filling what landed later."""
    d = os.path.join(repo, "checkpoints", str(CHAIN_ID)); out = {}
    for f in sorted(glob.glob(os.path.join(d, "[0-9]*.jsonl"))):
        with open(f) as fh:
            for l in fh:
                r = json.loads(l); out[r["height"]] = {"id": r.get("id"), **{k: r.get(k, "pending") for k in RECEIPTS}}
    rp = os.path.join(d, "receipts.jsonl")
    if os.path.exists(rp):
        with open(rp) as fh:
            for l in fh:
                r = json.loads(l)
                # a placeholder ('pending', 'not anchored yet') never replaces a receipt already read
                if r["height"] in out: out[r["height"]].update({k: r[k] for k in RECEIPTS if k in r and r[k] not in PLACEHOLDERS})
    return out

def _check(p, seen):
    c = p.get("checkpoint") or {}
    if p.get("kind") not in ("full", "delta"): return "kind is full or delta"
    if not isinstance(p.get("height"), int) or p["height"] <= 0: return "height"
    if not (isinstance(p.get("sha256"), str) and HEX64.fullmatch(p["sha256"])): return "sha256 is 64 lower hex"
    if not (isinstance(p.get("handoff_sha256"), str) and HEX64.fullmatch(p["handoff_sha256"])): return "handoff_sha256"
    if not (isinstance(p.get("cid"), str) and CID.fullmatch(p["cid"])): return "cid is a CIDv1 (base32)"
    if not (isinstance(p.get("handoff_cid"), str) and CID.fullmatch(p["handoff_cid"])): return "handoff_cid"
    if not isinstance(p.get("bytes"), int) or p["bytes"] <= 0: return "bytes"
    hx = lambda v: isinstance(v, str) and v.startswith("0x") and HEX64.fullmatch(v[2:]) is not None
    if not (isinstance(c.get("height"), int) and hx(c.get("id")) and hx(c.get("state_root"))):
        return "checkpoint {height, id, state_root} (id and state_root are 0x + 64 hex)"
    if p["kind"] == "delta" and p.get("base_height") not in seen: return "a delta's base_height must be a listed package"
    return None

def run(repo, packages, now=now, out=sys.stdout):
    pkgs = []
    with open(packages) as fh:
        for n, l in enumerate(fh, 1):
            if l.strip(): pkgs.append((n, json.loads(l)))
    cps, seen, last, entries = _checkpoints(repo), set(), 0, []
    for n, p in pkgs:
        why = _check(p, seen)
        if not why and p["height"] <= last: why = "heights must rise (%d after %d)" % (p["height"], last)
        rec = cps.get((p.get("checkpoint") or {}).get("height"))
        if not why and rec and rec["id"] != p["checkpoint"]["id"]:
            why = "checkpoint %d is %s in this repo, the package names %s" % (p["checkpoint"]["height"], rec["id"], p["checkpoint"]["id"])
        if why:
            print("STOP: package line %d: %s; nothing written" % (n, why), file=out); return 2
        seen.add(p["height"]); last = p["height"]
        e = {k: p[k] for k in ("height", "kind", "sha256", "bytes", "cid", "handoff_sha256", "handoff_cid") if k in p}
        if p["kind"] == "delta": e["base_height"] = p["base_height"]
        e["checkpoint"] = {**{k: p["checkpoint"][k] for k in ("height", "id", "state_root", "epoch") if k in p["checkpoint"]},
                           **{k: (rec or {}).get(k, "pending") for k in RECEIPTS}}
        # the reviewer 08:04Z: a checkpoint this repo has not recorded is said so, never cross-checked silently
        e["checkpoint"]["record"] = "this repo" if rec else "not in this repo"
        entries.append(e)
    d = os.path.join(repo, "manifests", str(CHAIN_ID)); os.makedirs(d, exist_ok=True)
    at = now()
    for e in entries:
        with open(os.path.join(d, "%d.json" % e["height"]), "w") as fh: json.dump({"chainId": CHAIN_ID, **e}, fh, indent=1, sort_keys=True)
    m = {"chainId": CHAIN_ID, "generated_at": at, "packages": entries[::-1],
         "verify": "each package: its sha256 equals the on-chain anchor; after install, the state root equals the certified checkpoint's (R39 RX1)"}
    p = os.path.join(d, "bootstrap.json")
    with open(p + ".new", "w") as fh: json.dump(m, fh, indent=1, sort_keys=True)
    os.replace(p + ".new", p)
    print(("manifest: %d package(s), newest %d" % (len(entries), entries[-1]["height"])) if entries else "manifest: no package published yet (empty)", file=out)
    return 0

if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit("usage: manifest.py <repo dir> <packages.jsonl>")
    sys.exit(run(sys.argv[1], sys.argv[2]))

#!/usr/bin/env python3
"""Records EVERY Atheron Lab (chain 28667) finality checkpoint into this repo, with its two anchor receipts.

Each run:
 1. reads aton_status from the Lab's public RPC and refuses (nothing written) another chain id, another finality genesis,
    or a newest checkpoint that is not mode 'verify' and anchored;
 2. reads the explorer's checkpoint list (/v1/checkpoints, newest first, 'before' paging, 100 a page) FORWARD from the
    last recorded height up to the node's finalized height, at most MAX_PAGES pages a run (the rest next run), and
    appends each checkpoint once, in height order, to checkpoints/28667/<UTC day of recorded_time>.jsonl;
    if a page holds the node's finalized height, the explorer's id there must equal the node's, else STOP;
 3. each line carries notary_tx, base_anchor_tx and base_block, or "pending"; a pending height is re-read for 48 hours
    and its receipts, when they land, are appended to receipts.jsonl (history lines are never rewritten);
 4. a hole in the explorer's list is written to gaps.jsonl, never skipped silently.
The very first run (no latest.json) records the newest checkpoint only. Standard library only; no secret is read.
  python3 scripts/record.py [repo dir]   (env ATON_LAB_RPC, ATON_EXPLORER_API)
"""
import datetime, json, os, sys, urllib.parse, urllib.request

CHAIN_ID = 28667
GENESIS = "0x26ccba764189b6c3764f13671fd6824e13e5d34c3faac54e801c99746a4822f2"
RPC = os.environ.get("ATON_LAB_RPC", "https://rpc-lab.aton-chain.com/public")
API = os.environ.get("ATON_EXPLORER_API", "https://explorer-api.aton-chain.com")
RECEIPTS = ("notary_tx", "base_anchor_tx", "base_block")
KEEP = ("height", "id", "epoch", "recorded_block", "recorded_time", "signers", "set_size", "share_bp")
PAGE = 100
# Each leg's first anchored checkpoint height (env ATON_NOTARY_FROM, ATON_BASE_FROM), pinned when the leg goes live; before
# it (or while unset) its receipt reads 'not anchored yet' and the height is never tracked as pending (the reviewer 09:57Z)
NOTARY_FROM = int(os.environ["ATON_NOTARY_FROM"]) if os.environ.get("ATON_NOTARY_FROM") else None
BASE_FROM = int(os.environ["ATON_BASE_FROM"]) if os.environ.get("ATON_BASE_FROM") else None
NOT_YET = "not anchored yet"
MAX_PAGES = 30
BACKFILL_PAGES = 10
PENDING_FOR_S = 48 * 3600

def _get(url, body=None):
    h = {"user-agent": "aton-lab-checkpoints"}
    if body is not None: h["content-type"] = "application/json"
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=30) as r:
        return json.load(r)

def fetch():
    return _get(RPC, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "aton_status", "params": []}).encode())["result"]

def page(before, limit):
    q = {"limit": limit}
    if before is not None: q["before"] = before
    return _get(API + "/v1/checkpoints?" + urllib.parse.urlencode(q))["items"]

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

class BadReceipt(Exception):
    pass

def _shape(k, v):
    """A served receipt must be a 0x + 64 hex tx hash, or for base_block a positive integer, else the run STOPs."""
    if k == "base_block":
        if not (isinstance(v, int) and not isinstance(v, bool) and v > 0): raise BadReceipt("%s %r" % (k, v))
    elif not (isinstance(v, str) and len(v) == 66 and v.startswith("0x") and all(c in "0123456789abcdef" for c in v[2:])):
        raise BadReceipt("%s %r" % (k, v))
    return v

def _receipts(it):
    h, out = it.get("height"), {}
    for k in RECEIPTS:
        start = NOTARY_FROM if k == "notary_tx" else BASE_FROM
        v = it.get(k)
        if v not in (None, ""): out[k] = _shape(k, v)
        elif start is None or not isinstance(h, int) or h < start: out[k] = NOT_YET
        else: out[k] = "pending"
    return out

def _row(it, read_at):
    r = {k: it[k] for k in KEEP if k in it}
    r.update(_receipts(it)); r.update({"chainId": CHAIN_ID, "read_at": read_at})
    return r

def _load(p, default):
    if not os.path.exists(p): return default
    with open(p) as fh: return json.load(fh)

def _write(p, obj):
    with open(p + ".new", "w") as fh: fh.write(json.dumps(obj, sort_keys=True) + "\n")
    os.replace(p + ".new", p)

def _append(p, rows):
    if not rows: return
    with open(p, "a") as fh:
        for r in rows: fh.write(json.dumps(r, sort_keys=True) + "\n")

def _day(r):
    t = r.get("recorded_time")
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d") if isinstance(t, int) else r["read_at"][:10]

def run(repo, fetch=fetch, now=now, out=sys.stdout, page=page, max_pages=MAX_PAGES):
    s = fetch(); f = s.get("finalized") or {}
    why = None
    if s.get("chainId") != CHAIN_ID: why = "chain id %r, not %d" % (s.get("chainId"), CHAIN_ID)
    elif s.get("finalityGenesis") != GENESIS: why = "finality genesis %r, not 28667's" % s.get("finalityGenesis")
    elif f.get("mode") != "verify" or f.get("anchored") is not True: why = "the finalized checkpoint is not verify and anchored"
    elif not isinstance(f.get("height"), int) or not str(f.get("id", "")).startswith("0x"): why = "no certified checkpoint in the answer"
    if why:
        print("STOP: " + why + "; nothing written", file=out); return 2
    top, at = f["height"], now()
    d = os.path.join(repo, "checkpoints", str(CHAIN_ID)); os.makedirs(d, exist_ok=True)
    latest_p, pend_p, cur_p = os.path.join(d, "latest.json"), os.path.join(d, "pending.json"), os.path.join(d, "cursor.json")
    latest = _load(latest_p, None)
    cursor = _load(cur_p, None)
    # 1. the items to record: the newest only on the first run, else forward from the last height
    if latest is None:
        got = page(top + 1, 1)
        items = [got[0]] if got and got[0].get("height") == top else [{"height": top, "id": f["id"], "epoch": f.get("epoch")}]
    else:
        # the explorer's own newest: above it is indexing lag (wait); an empty window below it is a hole (a gap, advance)
        newest = page(None, 1)
        target = min(top, newest[0]["height"]) if newest else (cursor or latest)["height"]
        items, last, pages, holes = [], (cursor or latest)["height"], 0, []
        while last < target and pages < max_pages:
            end = min(last + PAGE, target)
            got = sorted(page(end + 1, PAGE), key=lambda x: x["height"])
            pages += 1
            got = [x for x in got if last < x["height"] <= end]
            if not got:
                holes.append((last + 1, end)); last = end; continue
            items += got; last = end if got[-1]["height"] < end else got[-1]["height"]
            if got[-1]["height"] < end: holes.append((got[-1]["height"] + 1, end))
    if latest is None: last, holes = items[-1]["height"], []
    for it in items:
        if it.get("height") == top and it.get("id") != f["id"]:
            print("STOP: the explorer's checkpoint %d is %s, the node's is %s; nothing written" % (top, it.get("id"), f["id"]), file=out)
            return 3
    # 2. holes (between items, and the empty windows), merged when adjacent; rows; pending
    spans, prev = [], (cursor or latest or {}).get("height")
    for it in items:
        if prev is not None and it["height"] > prev + 1: spans.append((prev + 1, it["height"] - 1))
        prev = it["height"]
    spans = sorted(set(spans + holes))
    gaps = []
    for a, b in spans:
        if gaps and a <= gaps[-1]["to"] + 1: gaps[-1]["to"] = max(gaps[-1]["to"], b)
        else: gaps.append({"from": a, "to": b, "seen_at": at})
    try:
        rows = [_row(it, at) for it in items]
    except BadReceipt as e:
        print("STOP: a malformed receipt from the explorer (%s); nothing written" % e, file=out); return 4
    by_day = {}
    for r in rows: by_day.setdefault(_day(r), []).append(r)
    for day, rs in sorted(by_day.items()): _append(os.path.join(d, day + ".jsonl"), rs)
    _append(os.path.join(d, "gaps.jsonl"), gaps)
    pending = _load(pend_p, [])
    # 3. back-fill: re-read pending heights (newest first pages cover them), keep only those still under 48 h
    filled, still = [], []
    if pending:
        # oldest first (anchors land in height order), at most BACKFILL_PAGES windows a run; the rest stay pending
        want, seen, done = set(pending), {}, 0
        for h in sorted(pending):
            if h in seen: continue
            if done >= BACKFILL_PAGES: break
            for x in page(h + PAGE, PAGE): seen[x["height"]] = x
            done += 1
        for h in sorted(want):
            x = seen.get(h)
            try:
                rx = _receipts(x) if x else None
            except BadReceipt as e:
                print("STOP: a malformed receipt from the explorer (%s); nothing written" % e, file=out); return 4
            if rx and all(v != "pending" for v in rx.values()):
                filled.append(dict(height=h, filled_at=at, **rx))
            elif x is None or not isinstance(x.get("recorded_time"), int) or _age_ok(x["recorded_time"], at):
                still.append(h)
    _append(os.path.join(d, "receipts.jsonl"), filled)
    still += [r["height"] for r in rows if any(r[k] == "pending" for k in RECEIPTS)]
    _write(pend_p, sorted(set(still)))
    if rows: _write(latest_p, rows[-1])
    if latest is not None or rows: _write(cur_p, {"height": last if latest is not None else rows[-1]["height"]})
    print("recorded %d checkpoint(s) up to %s, %d receipt(s) filled, %d pending, %d gap(s)" %
          (len(rows), rows[-1]["height"] if rows else (latest or {}).get("height"), len(filled), len(set(still)), len(gaps)), file=out)
    return 0

def _age_ok(recorded_time, at):
    t = datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    return t - recorded_time < PENDING_FOR_S

if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..")))

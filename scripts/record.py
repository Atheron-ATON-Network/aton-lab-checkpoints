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
 4. a hole in the explorer's list is written to gaps.jsonl, never skipped silently;
 5. (v6) the Base leg is read from Base ITSELF, not the explorer: the AtonAnchor contract's (env ATON_BASE_ANCHOR)
    Anchored(height, checkpointId, atonNotaryTx) events, by eth_getLogs over TWO public Base RPCs that must agree, up to
    Base's finalized block, from the contract's deploy block (env ATON_BASE_ANCHOR_FROM_BLOCK) on the first run, then from
    base_cursor.json; each event is kept only if Base's own idOf(height) equals its checkpointId (else failures.jsonl),
    appended once to base_anchors.jsonl, and fills that height's base_anchor_tx and base_block.
The very first run (no latest.json) records the newest checkpoint only. Standard library only; no secret is read.
  python3 scripts/record.py [repo dir]   (env ATON_LAB_RPC, ATON_EXPLORER_API, ATON_BASE_RPCS; the legs' settings from
  repo variables or, v6.2, anchors.json at the repo's root)
"""
import datetime, json, os, sys, urllib.error, urllib.parse, urllib.request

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
# v7.1: each leg's public link in the day files (the coordinator 16 Dec 16:40Z (A))
BASE_TX_URL, NOTARY_TX_URL = "https://basescan.org/tx/", "https://explorer.aton-chain.com/lab/tx/"
# each chain's public tx page, PINNED in code by chain id (security-ops 16:49Z L1/L2: never steered by the runner's env)
TX_URL_BY_CHAIN = {8453: "https://basescan.org/tx/", 143: "https://monadscan.com/tx/"}
MONAD_FIELDS = ("monad_anchor_tx", "monad_block", "monad_covered_by", "monad_link")
PENDING_MARK = "\x00pending"  # a leg kept pending whatever its start (a does_not_verify read, or an unread answer)
MAX_PAGES = 30
BACKFILL_PAGES = 10
BACKFILL_ANCHORS = 100
GAP_PAGES = 10  # explorer pages a run spends re-reading open gaps (heights the explorer may re-index), oldest gap first  # per-height anchor reads for pending checkpoints, oldest first, per run
PENDING_FOR_S = 48 * 3600
# v6, the Base leg: AtonAnchor (atheron-one-contracts dao/src/anchor/AtonAnchor.sol) on Base 8453, set by repo variables
# once deployed; public RPCs only, tried in order per call
BASE_ANCHOR = os.environ.get("ATON_BASE_ANCHOR", "").strip().lower() or None
BASE_ANCHOR_FROM_BLOCK = int(os.environ["ATON_BASE_ANCHOR_FROM_BLOCK"]) if os.environ.get("ATON_BASE_ANCHOR_FROM_BLOCK") else None
BASE_RPCS = [u.strip() for u in os.environ.get("ATON_BASE_RPCS", "https://base-rpc.publicnode.com,https://base.public.blockpi.network/v1/rpc/public,https://base.drpc.org,https://mainnet.base.org").split(",") if u.strip()]
BASE_CHAIN = "0x2105"  # 8453
# v7, the Monad leg (Shawn 12 Dec; the coordinator 15 Dec 19:09Z (C)): the same AtonAnchor contract on Monad mainnet, read
# from Monad itself exactly as Base is; set by anchors.json monad_anchor + monad_anchor_from_block once deployed
MONAD_ANCHOR = os.environ.get("ATON_MONAD_ANCHOR", "").strip().lower() or None
MONAD_ANCHOR_FROM_BLOCK = int(os.environ["ATON_MONAD_ANCHOR_FROM_BLOCK"]) if os.environ.get("ATON_MONAD_ANCHOR_FROM_BLOCK") else None
MONAD_RPCS = [u.strip() for u in os.environ.get("ATON_MONAD_RPCS", "https://rpc2.monad.xyz,https://infra.originstake.com/monad/evm,https://monad-mainnet.drpc.org,https://rpc.ankr.com/monad_mainnet,https://rpc3.monad.xyz,https://rpc.monad.xyz").split(",") if u.strip()]
MONAD_CHAIN = "0x8f"  # 143, Monad mainnet: the chain the Monad key (MK1) posts to
MONAD_TX_URL = TX_URL_BY_CHAIN[int(MONAD_CHAIN, 16)]
# eth_getLogs caps, probed 15 Dec 19:1xZ / 22:4xZ; the agreeing pair is always two OPERATORS (security-ops 20:02Z M1):
# monad.xyz, originstake.com, drpc.org, ankr.com
MONAD_RPC_SPAN = {"https://rpc2.monad.xyz": 10000, "https://rpc3.monad.xyz": 1000, "https://infra.originstake.com/monad/evm": 1000}
ANCHORED_TOPIC = "0xba6fa5dea6400fd3f16d05cd937a297f64cef648be1045ecd472456d19d0e3f7"  # keccak256("Anchored(uint64,bytes32,bytes32)")
ID_OF = "0xa31b5de5"  # keccak256("idOf(uint64)")[:4]
BASE_SPAN = 100  # Base blocks per eth_getLogs: the free public RPCs' cap (drpc 100; probed 9 Dec 17:2xZ)
BASE_CALLS = 60  # windows a run: at 100 blocks 6,000 (~3.3 h of Base); at 5,000 (two wide RPCs) 300,000 (~7 days)
# v6.7 (the coordinator 15 Dec, Shawn P0: the scan sat ~126k blocks behind): each RPC's eth_getLogs range cap, probed 15 Dec
# ~04:0xZ with the AtonAnchor filter; a window is the SMALLER of the agreeing pair's, so no block is ever skipped
BASE_RPC_SPAN = {"https://base-rpc.publicnode.com": 10000, "https://base.public.blockpi.network/v1/rpc/public": 5000}
RANGES_A_RUN = 20  # v6.8: Base anchors whose range is filled a run (2 explorer reads each); the rest wait (base_ranges.json)
BASE_EVENTS = 400  # no new window once this many events are read (one idOf call each): ~80 a run land at ~320 checkpoints/h

RETRY_WAITS = (2, 4, 8)  # v6.4 (the coordinator 15:12Z): a 5xx or a dropped connection is retried 3 times, 14 s at most,
# on the run's few reads only (fetch, page); anchor() and the Base RPC stay single-shot (the reviewer 17:25Z HIGH)
SLEEP = None  # time.sleep; the tests put their own

def _get(url, body=None, retry=False):
    import time
    h = {"user-agent": "aton-lab-checkpoints"}
    if body is not None: h["content-type"] = "application/json"
    for wait in (RETRY_WAITS if retry else ()) + (None,):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code < 500 or wait is None: raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if wait is None: raise
        (SLEEP or time.sleep)(wait)

def fetch():
    return _get(RPC, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "aton_status", "params": []}).encode(), retry=True)["result"]

def anchor(h, sleep=None):
    """chain-explorer #68: /v1/checkpoints/<h>/anchor, the notary proof VERIFIED by the explorer; None before it exists.
    A 429 waits Retry-After (at most 30 s) and retries once; any other failure answers {'status': 'unread'}, so THAT
    height stays pending and the run goes on (the reviewer 19:14Z LOW)."""
    import time
    sleep = sleep or time.sleep
    for attempt in (1, 2):
        try:
            return _get(API + "/v1/checkpoints/%d/anchor" % h)
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if e.code == 429 and attempt == 1:
                try: wait = min(30, max(1, int(e.headers.get("Retry-After", "5"))))
                except (TypeError, ValueError): wait = 5
                sleep(wait); continue
            return {"status": "unread", "reason": "HTTP %d" % e.code}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            return {"status": "unread", "reason": type(e).__name__}
    return {"status": "unread", "reason": "HTTP 429 twice"}

class BaseUnread(Exception):
    pass

# v6.6, the third receipt: AtonAnchorReceipt on 28667 (atheron-one-contracts dao/src/anchor/AtonAnchorReceipt.sol), sent by
# its immutable receipt key; read from the Lab's logs route (the public route serves no eth_getLogs), and each event kept
# only if it equals the Base anchor this repo already read from Base itself
RECEIPT_CONTRACT = os.environ.get("ATON_RECEIPT_CONTRACT", "").strip().lower() or None
RECEIPT_POSTER = os.environ.get("ATON_RECEIPT_POSTER", "").strip().lower() or None
RECEIPT_FROM_BLOCK = int(os.environ["ATON_RECEIPT_FROM_BLOCK"]) if os.environ.get("ATON_RECEIPT_FROM_BLOCK") else None
LOGS_RPC = os.environ.get("ATON_LAB_LOGS_RPC", "https://wallet-rpc-lab.aton-chain.com/wallet")
RECEIPTED_TOPIC = "0x486dda5b766f254221fbd109e88ba24c6cab3ceae28bb32500a5bcfc268bc902"  # keccak256("Receipted(uint64,bytes32,address,bytes32,uint64)")
RECEIPT_SPAN, RECEIPT_CALLS, RECEIPT_CONF = 1000, 20, 20  # blocks per eth_getLogs, windows a run, blocks kept back from the head

def lab_logs(method, params):
    try:
        r = _get(LOGS_RPC, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise BaseUnread("%s %s" % (LOGS_RPC, type(e).__name__))
    if "result" not in r: raise BaseUnread("%s error %s" % (LOGS_RPC, str(r.get("error"))[:80]))
    return r["result"]

def read_receipts(rpc, cursor, base_by_h, at):
    """Receipted events up to the head less RECEIPT_CONF: (kept, failures, new cursor block or None, note). An event whose
    height has no Base anchor read yet stops the reading at its block (re-read next run); a mismatch is a failure."""
    if RECEIPT_CONTRACT is None or RECEIPT_POSTER is None: return [], [], None, ""
    lo = cursor + 1 if cursor is not None else RECEIPT_FROM_BLOCK
    if lo is None: return [], [], None, "; receipts skipped: no receipt_from_block"
    kept, fails, done = [], [], None
    try:
        top = int(rpc("eth_blockNumber", []), 16) - RECEIPT_CONF
        for _ in range(RECEIPT_CALLS):
            if lo > top: break
            hi = min(lo + RECEIPT_SPAN - 1, top)
            logs = rpc("eth_getLogs", [{"address": RECEIPT_CONTRACT, "topics": [RECEIPTED_TOPIC], "fromBlock": hex(lo), "toBlock": hex(hi)}])
            got, bad, stop = [], [], None
            for lg in sorted(logs, key=lambda x: (int(x["blockNumber"], 16), int(x.get("logIndex", "0x0"), 16))):
                t = [str(x).lower() for x in (lg.get("topics") or [])]
                if str(lg.get("address", "")).lower() != RECEIPT_CONTRACT or not t or t[0] != RECEIPTED_TOPIC or lg.get("removed"): continue
                blk, tx, data = int(lg["blockNumber"], 16), str(lg.get("transactionHash", "")).lower(), str(lg.get("data", "")).lower()
                if len(t) != 4 or not all(map(_hex32, t[1:])) or not _hex32(tx) or len(data) != 130:
                    bad.append({"height": None, "leg": "receipt", "reason": "a malformed Receipted log", "aton_receipt_tx": tx, "seen_at": at}); continue
                h, poster = int(t[1], 16), "0x" + t[3][-40:]
                cid, bblock = "0x" + data[2:66], int(data[66:], 16)
                b = base_by_h.get(h)
                if poster != RECEIPT_POSTER: why = "sent by %s, not the receipt key" % poster
                elif b is None: stop = blk; break
                elif (b["base_anchor_tx"], b["base_block"], b.get("base_checkpoint_id")) != (t[2], bblock, cid):
                    why = "does not equal the Base anchor read from Base (tx %s block %s)" % (b["base_anchor_tx"], b["base_block"])
                else:
                    got.append({"height": h, "aton_receipt_tx": tx, "aton_receipt_block": blk, "base_anchor_tx": t[2], "read_at": at}); continue
                bad.append({"height": h, "leg": "receipt", "reason": "Receipted " + why, "aton_receipt_tx": tx, "seen_at": at})
            if stop is not None:
                kept += [g for g in got if g["aton_receipt_block"] < stop]; fails += [x for x in bad]
                return kept, fails, stop - 1, "; receipts wait at 28667 block %d (its Base anchor not read yet)" % stop
            kept += got; fails += bad; done, lo = hi, hi + 1
    except (BaseUnread, KeyError, TypeError, ValueError) as e:
        return kept, fails, done, "; receipts unread (%s), cursor kept" % e
    return kept, fails, done, ""

def _rpc(u, method, params):
    """One JSON-RPC call to ONE Base RPC; BaseUnread if it does not answer."""
    try:
        r = _get(u, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode())
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise BaseUnread("%s %s" % (u, type(e).__name__))
    if "result" not in r: raise BaseUnread("%s error %s" % (u, str(r.get("error"))[:80]))
    return r["result"]

class _Rpc:
    """One public RPC: called as (method, params) -> result; .span its eth_getLogs range cap."""
    def __init__(self, url, spans=None): self.url, self.span = url, (BASE_RPC_SPAN if spans is None else spans).get(url, BASE_SPAN)
    def __call__(self, method, params): return _rpc(self.url, method, params)

def operator(url):
    """Who runs an RPC, by its registered domain (the host's last two labels): two RPCs of one operator are one word."""
    host = urllib.parse.urlparse(url).hostname or ""
    return ".".join(host.split(".")[-2:])

def base_rpcs():
    """The public Base RPCs, in order."""
    return [_Rpc(u) for u in BASE_RPCS]

def monad_rpcs():
    """The public Monad RPCs, in order."""
    return [_Rpc(u, MONAD_RPC_SPAN) for u in MONAD_RPCS]

def _hex32(v):
    return isinstance(v, str) and len(v) == 66 and v.startswith("0x") and all(c in "0123456789abcdef" for c in v[2:].lower())

def _logs(rpc, lo, hi, addr=None):
    """The window's Anchored logs from one RPC, each as its fields (sorted), for comparing two RPCs' answers."""
    out = []
    addr = BASE_ANCHOR if addr is None else addr
    for lg in rpc("eth_getLogs", [{"address": addr, "topics": [ANCHORED_TOPIC], "fromBlock": hex(lo), "toBlock": hex(hi)}]):
        t = [str(x).lower() for x in (lg.get("topics") or [])]
        if str(lg.get("address", "")).lower() != addr or not t or t[0] != ANCHORED_TOPIC or lg.get("removed"): continue
        out.append((tuple(t), str(lg.get("data", "")).lower(), str(lg.get("transactionHash", "")).lower(),
                    str(lg.get("blockNumber", "")), str(lg.get("logIndex", "0x0"))))
    return sorted(out)

def read_base(rpcs, cursor, at, addr=None, chain=None, from_block=None, name="Base"):
    """Anchored events from Base up to its finalized block: (events, failures, new cursor block or None, note).
    TWO public RPCs (the first two that answer as Base) must agree, so one wrong or hostile RPC cannot write the repo
    (the reviewer 16:15Z MEDIUM): the finalized block is the lower of theirs, each window's logs must be EQUAL from both,
    and idOf is re-checked on the SECOND, never on the RPC the logs came from alone. A window is all or nothing; an
    unreadable or disputed window ends the reading there, keeping the windows already read."""
    if name == "Base": addr, chain, from_block = BASE_ANCHOR, BASE_CHAIN, BASE_ANCHOR_FROM_BLOCK  # the Base leg as before
    if addr is None: return [], [], None, ""
    ok, wrong, same = [], 0, 0
    for r in rpcs:
        if ok and getattr(r, "url", None) and getattr(ok[0][0], "url", None) and operator(r.url) == operator(ok[0][0].url):
            same += 1; continue  # the pair is two operators, never one party's word twice (security-ops 20:02Z M1)
        try:
            if r("eth_chainId", []) != chain: wrong += 1; continue
            t = int(r("eth_getBlockByNumber", ["finalized", False])["number"], 16)
            # it must serve eth_getLogs too (mainnet.base.org answers 429 to it from here)
            r("eth_getLogs", [{"address": addr, "topics": [ANCHORED_TOPIC], "fromBlock": hex(t), "toBlock": hex(t)}])
            ok.append((r, t))
        except (BaseUnread, KeyError, TypeError, ValueError):
            continue
        if len(ok) == 2: break
    if len(ok) < 2:
        return [], [], None, "; %s unread: fewer than two RPCs answered as %s (%d not %s%s), its cursor kept" % (
            name, name, wrong, name, ", %d passed over as one operator" % same if same else "")
    (a, ta), (b, tb) = ok
    top, span = min(ta, tb), min(getattr(a, "span", BASE_SPAN), getattr(b, "span", BASE_SPAN))
    lo = cursor + 1 if cursor is not None else from_block
    if lo is None: return [], [], None, "; %s leg skipped: no anchor_from_block" % name
    evs, fails, done, note = [], [], None, ""
    for _ in range(BASE_CALLS):
        if lo > top or len(evs) >= BASE_EVENTS: break
        hi = min(lo + span - 1, top)
        try:
            la = _logs(a, lo, hi, addr)
            if la != _logs(b, lo, hi, addr):
                note = "; " + name + " window %d-%d DISPUTED: two RPCs gave different logs, its cursor kept" % (lo, hi); break
            got, bad = [], []
            for t, data, tx, blk, li in la:
                if len(t) != 3 or not all(map(_hex32, t[1:])) or not _hex32(data) or not _hex32(tx):
                    bad.append({"height": int(t[1], 16) if len(t) > 1 and _hex32(t[1]) else None, "leg": name.lower(),
                                "reason": "a malformed Anchored log", "base_anchor_tx": tx, "seen_at": at}); continue
                h, leaf = int(t[1], 16), t[2]
                stored = str(b("eth_call", [{"to": addr, "data": ID_OF + "%064x" % h}, "finalized"])).lower()
                if stored != leaf:
                    bad.append({"height": h, "leg": name.lower(), "reason": "%s idOf(%d) is %s, the event says %s" % (name, h, stored, leaf),
                                "base_anchor_tx": tx, "seen_at": at}); continue
                got.append({"height": h, "base_checkpoint_id": leaf, "aton_notary_tx": data, "base_anchor_tx": tx,
                            "base_block": int(blk, 16), "base_log_index": int(li, 16), "read_at": at})
        except (BaseUnread, KeyError, TypeError, ValueError) as e:
            note = "; %s unread at block %d (%s)" % (name, lo, e); break
        evs += got; fails += bad; done, lo = hi, hi + 1
    return evs, fails, done, note

def page(before, limit):
    q = {"limit": limit}
    if before is not None: q["before"] = before
    return _get(API + "/v1/checkpoints?" + urllib.parse.urlencode(q), retry=True)["items"]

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

def _merge(it, a):
    """The list item with the anchor answer folded in: 'anchored' gives notary_tx (+ anchored_at); 'does_not_verify'
    gives the words, never a tx; other legs' fields (Base) are taken from either source by their names."""
    it = dict(it)
    if a:
        st = a.get("status")
        if st == "anchored":
            it["notary_tx"] = a.get("notary_tx"); it["notary_anchored_at"] = a.get("anchored_at")
            if a.get("not_checked"): it["notary_not_checked"] = a["not_checked"]
        elif st == "does_not_verify":
            # NOT FINAL (the reviewer 19:14Z MEDIUM): the explorer can be wrong for a while (an index lag); the leg stays
            # pending, each such read goes to failures.jsonl, and only a read still saying so after 48 h is written
            it["notary_tx"] = PENDING_MARK; it["_notary_fail"] = a.get("reason") or "no reason given"
        elif st == "unread":
            it["notary_tx"] = PENDING_MARK
        for k in ("base_anchor_tx", "base_block"):
            if a.get(k) not in (None, ""): it[k] = a[k]
    return it

def _receipts(it):
    h, out = it.get("height"), {}
    for k in RECEIPTS:
        start = NOTARY_FROM if k == "notary_tx" else BASE_FROM
        v = it.get(k)
        if v == PENDING_MARK: out[k] = "pending"
        elif isinstance(v, str) and v.startswith("does not verify"): out[k] = v
        elif v not in (None, ""): out[k] = _shape(k, v)
        elif start is None or not isinstance(h, int) or h < start: out[k] = NOT_YET
        else: out[k] = "pending"
    return out

def _is_tx(v):
    return isinstance(v, str) and len(v) == 66 and v[:2] == "0x"

def _links(r):
    """v7.1: the covered_by and link fields a line carries for each leg, from its tx fields; a placeholder stays one."""
    out = {}
    b = r.get("base_anchor_tx")
    if "base_covered_by" not in r or not isinstance(r.get("base_covered_by"), int):
        out["base_covered_by"] = r["height"] if _is_tx(b) else b
    out["base_link"] = BASE_TX_URL + b if _is_tx(b) else b
    n = r.get("notary_tx")
    out["notary_link"] = NOTARY_TX_URL + n if _is_tx(n) else n
    m = r.get("monad_anchor_tx", NOT_YET)
    if "monad_anchor_tx" not in r: out.update({k: NOT_YET for k in MONAD_FIELDS})
    else: out["monad_link"] = MONAD_TX_URL + m if _is_tx(m) else m
    return out

def _row(it, read_at):
    r = {k: it[k] for k in KEEP if k in it}
    r.update(_receipts(it)); r.update(_links(r)); r.update({"chainId": CHAIN_ID, "read_at": read_at})
    if isinstance(it.get("notary_anchored_at"), int): r["notary_anchored_at"] = it["notary_anchored_at"]
    if isinstance(it.get("notary_not_checked"), str): r["notary_not_checked"] = it["notary_not_checked"]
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

def _fills(line):
    """The day-file fields one receipts.jsonl line lands: real values only (a placeholder never replaces a receipt)."""
    f = {}
    if _is_tx(line.get("base_anchor_tx")):
        top = (line.get("base_range") or [None, line["height"]])[1]
        f.update(base_anchor_tx=line["base_anchor_tx"], base_block=line.get("base_block"), base_covered_by=top,
                 base_link=BASE_TX_URL + line["base_anchor_tx"])
    if _is_tx(line.get("notary_tx")):
        f.update(notary_tx=line["notary_tx"], notary_link=NOTARY_TX_URL + line["notary_tx"])
    elif isinstance(line.get("notary_tx"), str) and line["notary_tx"].startswith("does not verify"):
        f.update(notary_tx=line["notary_tx"], notary_link=line["notary_tx"])
    if _is_tx(line.get("monad_anchor_tx")):
        f.update(monad_anchor_tx=line["monad_anchor_tx"], monad_block=line.get("monad_block"), monad_covered_by=line["height"],
                 monad_link=MONAD_TX_URL + line["monad_anchor_tx"])
    if _is_tx(line.get("aton_receipt_tx")):
        f.update(aton_receipt_tx=line["aton_receipt_tx"], aton_receipt_block=line.get("aton_receipt_block"))
    return f

def _fill_days(d, lines):
    """v7.1: fold receipts into their day-file lines IN PLACE (receipts.jsonl stays the append-only log; git keeps every
    earlier version). Only day files whose height span meets an update are read and rewritten."""
    upd = {}
    for l in lines:
        f = _fills(l)
        if f: upd.setdefault(l["height"], {}).update(f)
    if not upd: return 0
    lo, hi, n = min(upd), max(upd), 0
    for name in sorted(os.listdir(d)):
        if not (name[:4].isdigit() and name.endswith(".jsonl")): continue
        p = os.path.join(d, name)
        with open(p) as fh: rows = [json.loads(l) for l in fh if l.strip()]
        if not rows or rows[-1].get("height", -1) < lo or rows[0].get("height", hi + 1) > hi:
            if not any(lo <= r.get("height", -1) <= hi for r in rows): continue
        changed = False
        for r in rows:
            f = upd.get(r.get("height"))
            if f:
                for k, v in f.items():
                    if r.get(k) != v: r[k] = v; changed = True
                for k, v in _links(r).items():
                    if k not in f and r.get(k) != v: r[k] = v; changed = True
        if changed:
            with open(p + ".new", "w") as fh:
                for r in rows: fh.write(json.dumps(r, sort_keys=True) + "\n")
            os.replace(p + ".new", p); n += 1
    return n

def _newest(d, ledger, at_tx, url):
    p = os.path.join(d, ledger)
    if not os.path.exists(p): return NOT_YET
    last = None
    with open(p) as fh:
        for l in fh:
            if l.strip(): last = json.loads(l)
    if not last: return NOT_YET
    tx = last.get(at_tx)
    return {"height": last["height"], "tx": tx, "block": last.get(at_tx.replace("anchor_tx", "block")),
            "link": url + tx if _is_tx(tx) else tx}  # a placeholder alone, never glued to a link base

def _day(r):
    t = r.get("recorded_time")
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d") if isinstance(t, int) else r["read_at"][:10]

def _with_base(it, known):
    """Base's own answer wins over anything the explorer served for the Base leg."""
    k = known.get(str(it.get("height")))
    return dict(it, base_anchor_tx=k["base_anchor_tx"], base_block=k["base_block"]) if k else it

CONFIG = {  # anchors.json key -> (env, the module setting, its check)
    "notary_from": ("ATON_NOTARY_FROM", "NOTARY_FROM", lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0),
    "base_from": ("ATON_BASE_FROM", "BASE_FROM", lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0),
    "base_anchor": ("ATON_BASE_ANCHOR", "BASE_ANCHOR", lambda v: isinstance(v, str) and len(v) == 42 and v[:2] == "0x"
                    and all(c in "0123456789abcdef" for c in v[2:].lower())),
    "base_anchor_from_block": ("ATON_BASE_ANCHOR_FROM_BLOCK", "BASE_ANCHOR_FROM_BLOCK",
                               lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0),
    "monad_anchor": ("ATON_MONAD_ANCHOR", "MONAD_ANCHOR", lambda v: isinstance(v, str) and len(v) == 42 and v[:2] == "0x"
                     and all(c in "0123456789abcdef" for c in v[2:].lower())),
    "monad_anchor_from_block": ("ATON_MONAD_ANCHOR_FROM_BLOCK", "MONAD_ANCHOR_FROM_BLOCK",
                                lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0),
    "receipt_contract": ("ATON_RECEIPT_CONTRACT", "RECEIPT_CONTRACT", lambda v: isinstance(v, str) and len(v) == 42 and v[:2] == "0x"
                         and all(c in "0123456789abcdef" for c in v[2:].lower())),
    "receipt_poster": ("ATON_RECEIPT_POSTER", "RECEIPT_POSTER", lambda v: isinstance(v, str) and len(v) == 42 and v[:2] == "0x"
                       and all(c in "0123456789abcdef" for c in v[2:].lower())),
    "receipt_from_block": ("ATON_RECEIPT_FROM_BLOCK", "RECEIPT_FROM_BLOCK", lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0),
}

def _settings(repo):
    """v6.2: anchors.json, committed at the repo's root, sets each leg's start and the Base contract when no repo variable
    does (a variable always wins), so going live is a reviewed commit. Returns why it is refused, or None."""
    p = os.path.join(repo, "anchors.json")
    if not os.path.exists(p): return None
    try:
        with open(p) as fh: cfg = json.load(fh)
    except ValueError as e:
        return "anchors.json is not JSON (%s)" % e
    if not isinstance(cfg, dict): return "anchors.json is not an object"
    for k, v in cfg.items():
        if k not in CONFIG: return "anchors.json names %r, not one of %s" % (k, ", ".join(CONFIG))
        if not CONFIG[k][2](v): return "anchors.json %s is %r" % (k, v)
    for k, v in cfg.items():
        env, name, _ = CONFIG[k]
        if not os.environ.get(env): globals()[name] = v.lower() if isinstance(v, str) else v
    return None

def _base_ranges(d, bevs, newest_h, anchor, at):
    """v6.8 (Shawn 11 Dec 11:19Z (2)): one Base anchor covers a range of checkpoints. For each Base anchor this repo read from
    Base itself, the explorer's verified 'base' object at its height names the range [from, to], INCLUSIVE (live 15 Dec:
    115228 in [114961, 115228], 115229 in [115229, 115411]); every height in it gets a Base receipt in receipts.jsonl, kept
    only if the explorer's to, tx, block and root equal the anchor read from Base, its 'from' equals the PREVIOUS Base
    anchor's height + 1 by this repo's ledger (Base-read data, the reviewer 06:50Z MED and security-ops P1), and a height
    inside names the same tx and range. The ledger's first anchor, with no previous one read, covers its own height only. At most RANGES_A_RUN a run; the rest, an unread explorer, or a range above
    the newest recorded height wait in base_ranges.json. The first run queues every anchor already in the ledger.
    Returns the failure lines."""
    ba_p, wr_p, rp = os.path.join(d, "base_anchors.jsonl"), os.path.join(d, "base_ranges.json"), os.path.join(d, "receipts.jsonl")
    ledger = {}
    if os.path.exists(ba_p):
        with open(ba_p) as fh:
            for l in fh:
                if l.strip(): e = json.loads(l); ledger[e["height"]] = e
    for e in bevs: ledger[e["height"]] = e
    state = _load(wr_p, None)
    wait = set((state or {}).get("wait", []) if state is not None else ledger) | {e["height"] for e in bevs}
    # once each: v6.10's narrower ranges, then v6.11's gap spans for ranges already filled (receipts are never written twice)
    requeued = state is None or ((state or {}).get("narrow_requeued") and (state or {}).get("gaps_requeued"))
    if not requeued:  # v6.10, once: the ranges refused before narrower ranges were taken
        fp = os.path.join(d, "failures.jsonl")
        if os.path.exists(fp):
            with open(fp) as fh:
                wait |= {x["height"] for x in (json.loads(l) for l in fh if l.strip())
                         if x.get("leg") == "base" and str(x.get("reason", "")).startswith("the explorer's Base range")}
    wait = sorted(wait)
    have = set()
    if os.path.exists(rp):
        with open(rp) as fh: have = {r["height"] for r in (json.loads(l) for l in fh if l.strip()) if r.get("leg") == "base"}
    out, fails, keep, done, gaps_out = [], [], [], 0, []
    heights = sorted(ledger)
    for top in wait:
        e = ledger.get(top)
        if e is None: continue
        if top > newest_h or done >= RANGES_A_RUN: keep.append(top); continue
        done += 1
        b = ((anchor(top) or {}).get("base") or {})
        if b.get("status") != "verified": keep.append(top); continue
        prev = max((h for h in heights if h < top), default=None)
        ef = b.get("from")
        f = top if prev is None else prev + 1  # the start by the ledger alone
        # v6.10 (16 Dec): a range starting ABOVE the ledger's start is a smaller claim (early anchors skipped heights) and
        # is filled from the explorer's start; one starting BELOW it is a failure, never an over-claim
        narrow = prev is not None and isinstance(ef, int) and not isinstance(ef, bool) and f < ef <= top
        ok = (b.get("to") == top and str(b.get("tx", "")).lower() == e["base_anchor_tx"] and b.get("block") == e["base_block"]
              and str(b.get("base_root", "")).lower() == e.get("base_checkpoint_id") and (prev is None or ef == f or narrow))
        skipped = (top if prev is None else prev + 1, ef - 1) if narrow else None
        if narrow: f = ef
        if ok:
            mid = ((anchor((f + top) // 2) or {}).get("base") or {})
            if mid.get("status") != "verified": keep.append(top); continue
            ok = str(mid.get("tx", "")).lower() == e["base_anchor_tx"] and mid.get("from") == ef and mid.get("to") == top
        if not ok:
            fails.append({"height": top, "leg": "base", "reason": "the explorer's Base range does not equal the anchor read from Base (start by the ledger %s): %s"
                          % (f, json.dumps({k: b.get(k) for k in ("from", "to", "tx", "block", "base_root")})), "seen_at": at})
            continue
        if skipped:  # the reviewer 02:25Z LOW-CK1: the heights a narrower range leaves out are written down, never hidden
            gaps_out.append({"from": skipped[0], "to": skipped[1], "anchor": top, "base_anchor_tx": e["base_anchor_tx"],
                             "reason": "the explorer's verified range starts at %d, above the ledger's %d: no Base receipt" % (f, skipped[0]), "seen_at": at})
        for h in range(f, top + 1):
            if h not in have:
                out.append({"height": h, "base_anchor_tx": e["base_anchor_tx"], "base_block": e["base_block"], "base_root": e["base_checkpoint_id"],
                            "base_range": [f, top], "filled_at": at, "leg": "base"}); have.add(h)
    _append(rp, out)
    _append(os.path.join(d, "base_gaps.jsonl"), gaps_out)
    _write(wr_p, {"wait": keep, "updated_at": at, "narrow_requeued": True, "gaps_requeued": True})
    return fails

def run(repo, fetch=fetch, now=now, out=sys.stdout, page=page, max_pages=MAX_PAGES, anchor=anchor, base=None, lab_logs=lab_logs, monad=None):
    bad = _settings(repo)
    if bad:
        print("STOP: " + bad + "; nothing written", file=out); return 5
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
    rcp_p, df_p = os.path.join(d, "receipts.jsonl"), os.path.join(d, "days_filled.json")
    rcp_n0 = 0  # v7.1: where receipts.jsonl ended before this run (all of it once, for the backfill)
    if os.path.exists(rcp_p) and os.path.exists(df_p):
        with open(rcp_p) as fh: rcp_n0 = sum(1 for _ in fh)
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
    # 2b. open gaps (the explorer's index holes, kept 48 h): re-read; any height it now lists is recorded, marked late
    og_p = os.path.join(d, "open_gaps.json")
    if os.path.exists(og_p): open_gaps = _load(og_p, [])
    else:
        open_gaps = []
        gp = os.path.join(d, "gaps.jsonl")
        if os.path.exists(gp):
            with open(gp) as fh:
                open_gaps = [g for g in (json.loads(l) for l in fh if l.strip()) if _age_s(g["seen_at"], at) < PENDING_FOR_S]
    late, kept, spent = [], [], 0
    for g in sorted(open_gaps, key=lambda g: g["from"]):
        if _age_s(g["seen_at"], at) >= PENDING_FOR_S: continue
        if spent >= GAP_PAGES: kept.append(g); continue
        found, before = {}, g["to"] + 1
        while before > g["from"] and spent < GAP_PAGES:
            got = page(before, PAGE); spent += 1
            for x in got:
                if g["from"] <= x["height"] <= g["to"]: found[x["height"]] = x
            if not got or min(x["height"] for x in got) <= g["from"]: break
            before = min(x["height"] for x in got)
        late += [dict(found[h], late=True) for h in sorted(found)]
        run_from = None
        for h in range(g["from"], g["to"] + 2):
            if h <= g["to"] and h not in found:
                if run_from is None: run_from = h
            elif run_from is not None:
                kept.append({"from": run_from, "to": h - 1, "seen_at": g["seen_at"]}); run_from = None
    kept += [g for g in gaps]
    # 2c. the Base leg from Base itself; base_known.json holds Base answers for heights not recorded or still pending
    bcur_p, bk_p = os.path.join(d, "base_cursor.json"), os.path.join(d, "base_known.json")
    bevs, bfails, bdone, bnote = read_base(base_rpcs() if base is None else base, (_load(bcur_p, None) or {}).get("block"), at)
    known = _load(bk_p, {})
    for e in bevs: known[str(e["height"])] = {"base_anchor_tx": e["base_anchor_tx"], "base_block": e["base_block"]}
    try:
        items = [_with_base(_merge(it, anchor(it["height"])), known) for it in items]
        late = [_with_base(_merge(it, anchor(it["height"])), known) for it in late]
        rows = [_row(it, at) for it in items]
        late_rows = [dict(_row(it, at), late=True) for it in late]
    except BadReceipt as e:
        print("STOP: a malformed receipt from the explorer (%s); nothing written" % e, file=out); return 4
    by_day = {}
    for r in rows + late_rows: by_day.setdefault(_day(r), []).append(r)
    for day, rs in sorted(by_day.items()): _append(os.path.join(d, day + ".jsonl"), rs)
    _append(os.path.join(d, "gaps.jsonl"), gaps)
    pending = _load(pend_p, [])
    # 3. back-fill: re-read pending heights (newest first pages cover them), keep only those still under 48 h
    filled, still, fail_reads = [], [], []
    if pending:
        # oldest first (anchors land in height order), at most BACKFILL_PAGES windows a run; the rest stay pending
        want, seen, done = set(pending), {}, 0
        for h in sorted(pending):
            if h in seen: continue
            if done >= BACKFILL_PAGES: break
            for x in page(h + PAGE, PAGE): seen[x["height"]] = x
            done += 1
        for h in sorted(pending)[:BACKFILL_ANCHORS]:
            if h in seen: seen[h] = _merge(seen[h], anchor(h))
        for h in seen: seen[h] = _with_base(seen[h], known)
        for h in sorted(want):
            x = seen.get(h)
            try:
                rx = _receipts(x) if x else None
            except BadReceipt as e:
                print("STOP: a malformed receipt from the explorer (%s); nothing written" % e, file=out); return 4
            if x and x.get("_notary_fail"):
                fail_reads.append({"height": h, "leg": "notary", "reason": x["_notary_fail"], "seen_at": at})
                if isinstance(x.get("recorded_time"), int) and not _age_ok(x["recorded_time"], at):
                    rx = dict(rx, notary_tx="does not verify: %s" % x["_notary_fail"])
                    filled.append(dict(height=h, filled_at=at, final=True, **rx)); continue
            if rx and all(v != "pending" for v in rx.values()):
                # only what landed: a leg not started ('not anchored yet') is no receipt, and written after that leg's own
                # line it would contradict it (15 Dec: 116283's Notary fill after its Base range receipt)
                filled.append(dict(height=h, filled_at=at, **{k: v for k, v in rx.items() if v != NOT_YET}))
            elif x is None or not isinstance(x.get("recorded_time"), int) or _age_ok(x["recorded_time"], at):
                still.append(h)
    _append(os.path.join(d, "receipts.jsonl"), filled)
    fails = [{"height": it["height"], "leg": "notary", "reason": it["_notary_fail"], "seen_at": at} for it in items + late if it.get("_notary_fail")]
    _append(os.path.join(d, "failures.jsonl"), fails + fail_reads + bfails)
    # v6.5 (14 Dec): a Base anchor for a height already recorded (its row written in an earlier run) goes to receipts.jsonl
    # at once; rows are recorded before the poster anchors them, and a row not pending would never carry it. Once, the
    # Base anchors read before this change are backfilled the same way (base_receipts.json marks it done).
    if BASE_ANCHOR is not None and (latest is not None or rows):
        newest_h = last if latest is not None else rows[-1]["height"]
        ba_p, br_p = os.path.join(d, "base_anchors.jsonl"), os.path.join(d, "base_receipts.json")
        earlier = []
        if not os.path.exists(br_p) and os.path.exists(ba_p):
            with open(ba_p) as fh: earlier = [json.loads(l) for l in fh if l.strip()]
            rp = os.path.join(d, "receipts.jsonl")  # a backfill cut short before its mark: never twice (renders-2 10:18Z)
            if os.path.exists(rp):
                with open(rp) as fh: have = {r["height"] for r in (json.loads(l) for l in fh if l.strip()) if r.get("leg") == "base"}
                earlier = [e for e in earlier if e["height"] not in have]
        this_run = {r["height"] for r in rows + late_rows} | {f["height"] for f in filled}  # those carry it already
        base_filled = [{"height": e["height"], "base_anchor_tx": e["base_anchor_tx"], "base_block": e["base_block"],
                        "filled_at": at, "leg": "base"}
                       for e in earlier + bevs if e["height"] <= newest_h and not (e in bevs and e["height"] in this_run)]
        _append(os.path.join(d, "receipts.jsonl"), base_filled)
        if not os.path.exists(br_p): _write(br_p, {"backfilled_at": at, "count": len(earlier)})
    if BASE_ANCHOR is not None and (latest is not None or rows):
        rfails = _base_ranges(d, bevs, last if latest is not None else rows[-1]["height"], anchor, at)
        _append(os.path.join(d, "failures.jsonl"), rfails)
    _append(os.path.join(d, "base_anchors.jsonl"), bevs)
    # v7: the Monad leg, read from Monad itself as Base is; each anchor a receipts.jsonl line (leg monad)
    mnote, mevs = "", []
    if MONAD_ANCHOR is not None:
        mcur_p = os.path.join(d, "monad_cursor.json")
        mevs, mfails, mdone, mnote = read_base(monad_rpcs() if monad is None else monad, (_load(mcur_p, None) or {}).get("block"), at,
                                               addr=MONAD_ANCHOR, chain=MONAD_CHAIN, from_block=MONAD_ANCHOR_FROM_BLOCK, name="Monad")
        _append(os.path.join(d, "monad_anchors.jsonl"), [{("monad" + k[4:] if k.startswith("base") else k): v for k, v in e.items()} for e in mevs])
        # ANM3 (security-ops-chain; security-ops 20:02Z M2): where both legs anchored a height they must name the same
        # checkpoint id and Notary tx; a mismatch is a 'compare' failure and NO Monad receipt; a receipt says if compared
        bled = {}
        bp = os.path.join(d, "base_anchors.jsonl")
        if os.path.exists(bp):
            with open(bp) as fh:
                for l in fh:
                    if l.strip(): x = json.loads(l); bled[x["height"]] = x
        mrows = []
        for e in mevs:
            b = bled.get(e["height"])
            if b is not None and (b.get("base_checkpoint_id"), b.get("aton_notary_tx")) != (e["base_checkpoint_id"], e["aton_notary_tx"]):
                mfails.append({"height": e["height"], "leg": "compare", "reason": "Monad names %s / %s, Base %s / %s" % (
                    e["base_checkpoint_id"], e["aton_notary_tx"], b.get("base_checkpoint_id"), b.get("aton_notary_tx")),
                    "monad_anchor_tx": e["base_anchor_tx"], "seen_at": at}); continue
            mrows.append({"height": e["height"], "monad_anchor_tx": e["base_anchor_tx"], "monad_block": e["base_block"],
                          "compared": b is not None, "filled_at": at, "leg": "monad"})
        _append(os.path.join(d, "receipts.jsonl"), mrows)
        _append(os.path.join(d, "failures.jsonl"), mfails)
        if mdone is not None: _write(mcur_p, {"block": mdone})
    # v6.6: the third receipt, each matched against the Base anchors read from Base (the ledger + this run's)
    rcur_p = os.path.join(d, "receipt_cursor.json"); rnote, revs = "", []
    if RECEIPT_CONTRACT is not None:
        base_by_h = {}
        ba_p = os.path.join(d, "base_anchors.jsonl")
        if os.path.exists(ba_p):
            with open(ba_p) as fh:
                for l in fh:
                    if l.strip(): e = json.loads(l); base_by_h[e["height"]] = e
        revs, rfails, rdone, rnote = read_receipts(lab_logs, (_load(rcur_p, None) or {}).get("block"), base_by_h, at)
        _append(os.path.join(d, "aton_receipts.jsonl"), revs)
        _append(os.path.join(d, "receipts.jsonl"), [{"height": e["height"], "aton_receipt_tx": e["aton_receipt_tx"],
                                                     "aton_receipt_block": e["aton_receipt_block"], "filled_at": at, "leg": "receipt"} for e in revs])
        _append(os.path.join(d, "failures.jsonl"), rfails)
        if rdone is not None: _write(rcur_p, {"block": rdone})
    still += [r["height"] for r in rows + late_rows if any(r[k] == "pending" for k in RECEIPTS)]
    _write(og_p, kept)  # always: once seeded from gaps.jsonl, a rerun must never seed (and record late) again
    _write(pend_p, sorted(set(still)))
    # v7.1: every receipt landed since the run began (or, once, every one ever) folded into its day-file line
    landed = []
    if os.path.exists(rcp_p):
        with open(rcp_p) as fh:
            for i, l in enumerate(fh):
                if i >= rcp_n0 and l.strip(): landed.append(json.loads(l))
    days_rewritten = _fill_days(d, landed)
    if not os.path.exists(df_p): _write(df_p, {"backfilled_at": at, "receipts": len(landed)})
    if rows or latest is not None:
        L = dict(rows[-1] if rows else latest)
        L["newest_base"] = _newest(d, "base_anchors.jsonl", "base_anchor_tx", BASE_TX_URL)
        L["newest_monad"] = _newest(d, "monad_anchors.jsonl", "monad_anchor_tx", MONAD_TX_URL)
        nt = [x for x in landed if _is_tx(x.get("notary_tx"))]
        if nt: L["newest_notary"] = {"height": nt[-1]["height"], "tx": nt[-1]["notary_tx"], "link": NOTARY_TX_URL + nt[-1]["notary_tx"]}
        elif isinstance((latest or {}).get("newest_notary"), dict): L["newest_notary"] = latest["newest_notary"]
        if rows or L != latest: _write(latest_p, L)
    if BASE_ANCHOR is not None:
        newest_h = last if latest is not None else rows[-1]["height"]
        _write(bk_p, {k: v for k, v in known.items() if int(k) in set(still) or int(k) > newest_h})
        if bdone is not None: _write(bcur_p, {"block": bdone})
    if latest is not None or rows: _write(cur_p, {"height": last if latest is not None else rows[-1]["height"]})
    print("recorded %d checkpoint(s) up to %s, %d late from re-read gaps, %d receipt(s) filled, %d pending, %d new gap(s), %d gap(s) open, %d Base anchor(s) read%s" %
          (len(rows), rows[-1]["height"] if rows else (latest or {}).get("height"), len(late_rows), len(filled), len(set(still)), len(gaps), len(kept),
           len(bevs), bnote + ("; %d Monad anchor(s)%s" % (len(mevs), mnote) if MONAD_ANCHOR is not None else "") + ("; %d ATON receipt(s)" % len(revs) if RECEIPT_CONTRACT is not None else "") + rnote), file=out)
    return 0

def _age_s(stamp, at):
    f = lambda x: datetime.datetime.strptime(x, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    return f(at) - f(stamp)

def _age_ok(recorded_time, at):
    t = datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    return t - recorded_time < PENDING_FOR_S

if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..")))

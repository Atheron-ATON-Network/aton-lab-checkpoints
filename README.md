# Atheron Lab finality checkpoints (chain 28667)

Every 15 minutes this repo records **every** certified finality checkpoint of the Lab since the last run, in height order:

- `checkpoints/28667/<UTC day>.jsonl`: one line per checkpoint (`height`, `id`, `epoch`, `recorded_block`,
  `recorded_time`, `signers`, `set_size`, `share_bp`) and its two anchor receipts: `notary_tx` (the ATON Notary on
  28667) and `base_anchor_tx` + `base_block` (Base, 8453), or `"pending"` until they exist
- `checkpoints/28667/receipts.jsonl`: receipts that landed after their checkpoint was recorded (history is never rewritten)
- `checkpoints/28667/pending.json`: the heights still waiting for a receipt (kept 48 hours)
- `checkpoints/28667/gaps.jsonl`: any height the explorer did not list (never skipped silently)
- `checkpoints/28667/latest.json`: the newest recorded checkpoint
- `checkpoints/28667/open_gaps.json`: holes in the explorer's list from the last 48 hours, re-read every run; any height the
  explorer lists later is recorded then, marked `"late": true`
- `checkpoints/28667/failures.jsonl`: each read where the explorer could NOT verify an anchor proof (`does_not_verify`, with
  its reason). Such a receipt stays `"pending"` and is re-read for 48 hours (the explorer can be wrong for a while); only if it
  still does not verify after that is `"does not verify: <reason>"` written, in `receipts.jsonl`, marked final
- `checkpoints/28667/cursor.json`: how far the list has been read (it moves past a hole, which `gaps.jsonl` records)

The ATON notary receipt comes from `https://explorer-api.aton-chain.com/v1/checkpoints/<height>/anchor`, where the explorer
verifies the Notary's proof against the chain it holds (`notary_tx`, and `notary_anchored_at`).

The Base receipt is read from **Base itself**, not the explorer: the `AtonAnchor` contract (repo variable
`ATON_BASE_ANCHOR`; source in atheron-one-contracts `dao/src/anchor/AtonAnchor.sol`) emits
`Anchored(uint64 indexed height, bytes32 indexed checkpointId, bytes32 atonNotaryTx)` once per height. Each run reads those
events (`eth_getLogs` in 100-block windows from TWO public Base RPCs whose answers must be equal, else the window waits) up to Base's finalized block, from the contract's deploy block
(`ATON_BASE_ANCHOR_FROM_BLOCK`) on, and keeps an event only if the contract's own `idOf(height)`, read from the second RPC, equals its
`checkpointId` (else a `"leg": "base"` line in `failures.jsonl`). Files:

- `checkpoints/28667/base_anchors.jsonl`: every Base anchor once (`height`, `base_checkpoint_id`, `aton_notary_tx`,
  `base_anchor_tx`, `base_block`, `base_log_index`), the full history from the deploy on
- `checkpoints/28667/base_cursor.json`: the last Base block read; `base_known.json`: Base answers kept for heights not yet
  recorded or still pending

`base_checkpoint_id` is the checkpoint record's leaf (SHA-256 over the 133-byte record), not the explorer's `id`.
Check one yourself: `cast call <ATON_BASE_ANCHOR> "idOf(uint64)(bytes32)" <height> --rpc-url https://mainnet.base.org`.

The four settings can also be committed in `anchors.json` at the repo's root (a repo variable, when set, wins):
`{"notary_from": <height>, "base_from": <height>, "base_anchor": "<AtonAnchor address>", "base_anchor_from_block": <its
deploy block>}`; any other key or a malformed value stops the run, nothing written.

The third receipt is the ATON-side record of each Base anchor: the `AtonAnchorReceipt` contract on 28667 (source in
atheron-one-contracts `dao/src/anchor/AtonAnchorReceipt.sol`), sent only by its receipt key, emits
`Receipted(uint64 indexed height, bytes32 indexed baseTx, address indexed poster, bytes32 checkpointId, uint64 baseBlock)`.
Each run reads those events (`anchors.json`: `receipt_contract`, `receipt_poster`, `receipt_from_block`) and keeps one only
if its height, Base tx, Base block and checkpoint id equal the Base anchor this repo read from Base itself; else a
`"leg": "receipt"` line in `failures.jsonl`. Kept: `checkpoints/28667/aton_receipts.jsonl` and an `aton_receipt_tx` line in
`receipts.jsonl`; the bootstrap manifest carries `aton_receipt_tx` too.

A receipt reads `"not anchored yet"` for a checkpoint below its leg's first anchored height (`ATON_NOTARY_FROM`,
`ATON_BASE_FROM`, set when each leg goes live), and `"pending"` from that height until it is served.

The list comes from `https://explorer-api.aton-chain.com/v1/checkpoints`. A run first reads `aton_status` from the public
RPC `https://rpc-lab.aton-chain.com/public` and writes nothing unless the answer names chain 28667, its finality genesis
`0x26ccba764189b6c3764f13671fd6824e13e5d34c3faac54e801c99746a4822f2`, mode `verify` and anchored, and unless the
explorer's id for the node's finalized height equals the node's.

## The bootstrap manifest

`manifests/28667/bootstrap.json` indexes the Lab's snapshot packages (R39: a full package and 15-minute deltas, on IPFS),
newest first, and `manifests/28667/<height>.json` holds each one: its `sha256`, `bytes`, IPFS `cid`, the handoff-entries
file's `handoff_sha256` and `handoff_cid`, and the certified checkpoint whose state the package reproduces (`height`, `id`,
`state_root`, `epoch`) with that checkpoint's `notary_tx`, `base_anchor_tx` and `base_block`.

Trust nothing in it: a node checks each package's digest against the on-chain anchor, and after installing it checks its
state root against the certified checkpoint. The manifest is empty until the first package is published.

Check one yourself:

```
curl -s -H 'content-type: application/json' --data '{"jsonrpc":"2.0","id":1,"method":"aton_status","params":[]}' https://rpc-lab.aton-chain.com/public
```


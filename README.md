# Atheron Lab finality checkpoints (chain 28667)

Every 15 minutes this repo records **every** certified finality checkpoint of the Lab since the last run, in height order:

- `checkpoints/28667/<UTC day>.jsonl`: one line per checkpoint (`height`, `id`, `epoch`, `recorded_block`,
  `recorded_time`, `signers`, `set_size`, `share_bp`) and its two anchor receipts: `notary_tx` (the ATON Notary on
  28667) and `base_anchor_tx` + `base_block` (Base, 8453), or `"pending"` until they exist
- `checkpoints/28667/receipts.jsonl`: receipts that landed after their checkpoint was recorded (history is never rewritten)
- `checkpoints/28667/pending.json`: the heights still waiting for a receipt (kept 48 hours)
- `checkpoints/28667/gaps.jsonl`: any height the explorer did not list (never skipped silently)
- `checkpoints/28667/latest.json`: the newest recorded checkpoint
- `checkpoints/28667/cursor.json`: how far the list has been read (it moves past a hole, which `gaps.jsonl` records)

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


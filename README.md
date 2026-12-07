# Atheron Lab finality checkpoints (chain 28667)

Every 15 minutes this repo records the Lab's newest **certified finality checkpoint**, read from the public RPC
`https://rpc-lab.aton-chain.com/public` (`aton_status`), one JSON line per new checkpoint:

- `checkpoints/28667/<UTC day>.jsonl`: every recorded checkpoint, in order
- `checkpoints/28667/latest.json`: the newest one

Each line holds the checkpoint's `height`, `id`, `epoch`, `chainIndex`, `blockTime`, `anchored` and `mode`, the chain tip
at the read, and the read time. A checkpoint is only recorded when the answer names chain 28667, its finality genesis
`0x26ccba764189b6c3764f13671fd6824e13e5d34c3faac54e801c99746a4822f2`, mode `verify` and anchored.

Check one yourself:

```
curl -s -H 'content-type: application/json' --data '{"jsonrpc":"2.0","id":1,"method":"aton_status","params":[]}' https://rpc-lab.aton-chain.com/public
```

When the checkpoint notary runs, each line also gains its notarization transaction.

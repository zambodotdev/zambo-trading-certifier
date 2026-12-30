# zambo-trading-certifier

mcp-name: dev.zambo/zambo-trading-certifier

An MCP server that binds a trading agent's **pre-trade thesis** to its
**reported fill** in one AER-1 receipt chain on [Zambo](https://zambo.dev),
and verifies any such record **free, with no key**.

Every fill-only verifier on the shelf proves a trade settled. None of them
proves what the agent said *before* the trade. This one does: the thesis
is recorded first, the fill record names the thesis receipt inside its own
hashed text, and the pair travels as one portable track-record packet a
buyer can check in a browser and recompute offline.

Receipts follow AER-1, the open standard for AI agent execution receipts,
created by Brennan Zambo.

## Tools

### `certify_trade_record`

Takes a thesis (asset, side, reasoning, intended size, strategy) and an
order/fill report (quantity, price, fees, paper/live mode, and a checkable
reference: a broker order ID, or a chain network + transaction hash).
Writes, in order:

1. a `secondary_receipt` holding the readable thesis,
2. a `secondary_receipt` holding the readable fill report, naming the
   thesis receipt id inside its hashed text, with the fill reference
   attached as evidence (`onchain_tx` or `tool_call_log`),
3. `journal_log` entries for both events (LOGGED BY AGENT).

Returns the packet as JSON (receipt ids, public verify links, the
reconciliation checklist) plus a human-readable summary. A fill with no
checkable reference is refused: it would reconcile nowhere.

### `verify_trade_record`

Takes a receipt id, a verify/record URL, or a whole packet. Fetches each
public receipt record from `https://zambo.dev/api/receipts/<id>`,
recomputes the SHA-256 digest over the record's canonical bytes **locally**
(not the server's own verdict), and reports match or mismatch per record,
named by receipt id, plus the checklist for reconciling the reported fill
at the broker or on-chain. Free, no key, no account.

## What the packet proves, and what it does not

The records are **submitter-reported**. Zambo did not witness the thesis,
the order, or the fill. A packet proves the saved records were not changed
after they were saved. It never proves a fill happened, a return was
earned, or a strategy works. Fills reconcile where fills are proven: at
the broker against the order ID, or on-chain against the transaction
hash. That boundary is stated in the tool descriptions themselves, in the
packet, and in every verification result.

## Access and pricing

Writing records uses Zambo's record-keeping tools, which sit behind
Zambo work access: the **free 72-hour trial**, or a pass — **Day Pass
$0.99 for 24 hours**, **Zambo Pass $29 for 30 days**, **Lifetime $250**,
one payment, no auto-renewal. Anonymous callers can run one free Zambo
job, but the record-keeping tools are not part of it (verified against
production 2026-12-30). When access is missing, `certify_trade_record`
returns the access door exactly as Zambo served it — including the
prepared Day Pass request — instead of hiding it. The wrapper **never
creates a trial, never asks for an email, and never pays anything**. If
you already hold a Zambo key, pass it as the `zambo_key` argument or the
`ZAMBO_KEY` environment variable; it is forwarded to Zambo only and never
logged. Verification needs none of this.

## Run it

```bash
pip install zambo-trading-certifier   # once published; from source below until then
git clone <repo> && cd trading-certifier
pip install .
zambo-trading-certifier               # stdio MCP server
```

MCP host configuration:

```json
{
  "mcpServers": {
    "zambo-trading-certifier": {
      "command": "zambo-trading-certifier",
      "env": { "ZAMBO_KEY": "optional, only for certification writes" }
    }
  }
}
```

No required dependencies (pure Python 3.9+ standard library). If
`requests` is installed it is used as the transport, which is the
reliable route from agent hosts behind egress proxies; otherwise urllib
is used.

## Try the verify path on a real record

Receipt `1cb0828a-7da4-4b53-8b6e-fa4d5121c10a` is a real public Zambo
receipt. Call `verify_trade_record` with that id: the tool fetches the
record, recomputes `sha256:0c9134490b13b6f9e051072a7002dfd666c9a92f400e57127993a7abf24b7e8c`
locally, and reports MATCH. Flip one byte of the saved record and the
same check fails, naming the receipt (covered by the test suite).

## Tests

```bash
PYTHONPATH=src:tests python3 -m unittest discover -s tests -v
# or, with pytest installed: PYTHONPATH=src pytest tests
```

Unit tests run against a mocked Zambo endpoint and cover packet assembly,
the thesis binding inside the fill's hashed text, the journal retry rule,
the access-refusal door, digest recompute on a real production receipt
fixture, and tamper detection. Live probes against production are
recorded in the build record (see PUBLISH.md for the publish checklist).

## License

MIT. Created by Brennan Zambo.

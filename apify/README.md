# Zambo Trading Certifier (Apify shelf copy)

**Bind the call to the fill. Then let anyone check it.**

Signal sellers and trading agents get judged on screenshots. This MCP
server issues the alternative: a portable track-record packet. The
pre-trade thesis is recorded first, as a verifiable receipt. The reported
fill is recorded second, naming the thesis receipt inside its own hashed
text, with the broker order ID or the chain transaction hash attached as
the reference. Anyone holding the packet can verify it free, with no
account and no key, and reconcile the fill where fills are proven: at the
broker, or on-chain.

## The two tools

- `certify_trade_record` — takes a thesis (asset, side, reasoning,
  intended size, strategy) and a fill report (quantity, price, fees,
  paper/live, broker order ID or network + transaction hash), writes both
  to Zambo as linked AER-1 receipts plus a journal trail, and returns the
  packet: receipt ids, public verify links, and a human-readable summary.
- `verify_trade_record` — takes a receipt id, a verify link, or a whole
  packet. Fetches each public record, recomputes its SHA-256 digest over
  the canonical bytes locally, and reports match or mismatch per record,
  with the reconciliation checklist.

## What a packet proves, and what it does not

The records are submitter-reported. Zambo did not witness the thesis, the
order, or the fill. A packet proves the saved records were not changed
after they were saved: edit one word and the digest fails, by name. It
does not prove a fill happened, a return was earned, or a strategy works.
That is the honest shape of the product, and it is why the packet survives
a skeptical buyer: the claim it makes is exactly the claim it can prove.

## Pricing posture

- **Verification is free.** No key, no account, no charge, ever.
- **Certification rides your own Zambo access.** Writing records uses
  Zambo's record-keeping tools, which run on the free 72-hour trial or a
  pass: Day Pass $0.99 for 24 hours, Zambo Pass $29 for 30 days, Lifetime
  $250, one payment, no auto-renewal. If you have no access, the tool
  returns the access door instead of failing silently. It never creates a
  trial, never asks for an email, and never pays anything for you.
- This actor charges nothing itself in its current posture.

Receipts follow AER-1, the open standard for AI agent execution
receipts, created by Brennan Zambo. Link the packet from your sales page,
Discord, Whop, or GitHub: one append-only record covering the call and
the fill, checkable in a browser.

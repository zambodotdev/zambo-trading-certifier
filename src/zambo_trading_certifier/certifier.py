"""certify_trade_record: bind a pre-trade thesis to a reported fill in one
AER-1 receipt chain on Zambo, and return the pair as one portable
track-record packet.

The chain is three writes, in order:

1. A ``secondary_receipt`` holding the readable thesis, written before the
   fill record exists.
2. A ``secondary_receipt`` holding the readable order/fill report, which
   names the thesis receipt id inside its own hashed text, so the binding
   is part of the committed record, not a wrapper-side note.
3. ``journal_log`` entries for both events (LOGGED BY AGENT: Zambo received
   the reports; it did not observe the actions).

Everything in the packet is submitter-reported. The packet proves the
saved records were not changed after they were saved. It never proves a
fill happened; the fill reconciles at the broker or on-chain.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .client import (
    CertifierOptions,
    ReceiptRef,
    ZamboAccessRequired,
    ZamboWriteClient,
)
from .verify import reconciliation_checklist

PACKET_KIND = "zambo-trading-track-record"
PACKET_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_thesis_output(thesis: Dict[str, Any], recorded_at: str) -> str:
    lines = [
        "ZAMBO TRADING RECORD - PRE-TRADE THESIS (submitter-reported)",
        f"Asset: {thesis['asset']}",
        f"Side: {thesis['side']}",
    ]
    if thesis.get("intended_size"):
        lines.append(f"Intended size: {thesis['intended_size']}")
    if thesis.get("strategy"):
        lines.append(f"Strategy: {thesis['strategy']}")
    lines.append(f"Reasoning: {thesis['reasoning']}")
    lines.append(f"Recorded at: {recorded_at}")
    lines.append(
        "Note: this is the submitter's thesis, recorded before the reported "
        "fill below exists. Zambo did not witness any trade. A verifiable "
        "receipt proves this saved record was not changed after it was "
        "saved; it does not prove the trade happened."
    )
    return "\n".join(lines)


def build_fill_output(
    fill: Dict[str, Any], thesis: Dict[str, Any], thesis_receipt_id: str, recorded_at: str
) -> str:
    lines = [
        "ZAMBO TRADING RECORD - ORDER / FILL REPORT (submitter-reported)",
        f"Thesis receipt: {thesis_receipt_id}",
        f"Asset: {fill.get('asset') or thesis['asset']}",
        f"Side: {fill.get('side') or thesis['side']}",
        f"Quantity: {fill['quantity']}",
        f"Price: {fill['price']}",
    ]
    if fill.get("fees"):
        lines.append(f"Fees: {fill['fees']}")
    lines.append(f"Mode: {fill['mode']}")
    if fill.get("tx_hash"):
        lines.append(f"Venue: chain ({fill.get('network', 'unspecified network')})")
        lines.append(f"Transaction hash: {fill['tx_hash']}")
    else:
        venue = f"broker ({fill['broker']})" if fill.get("broker") else "broker"
        lines.append(f"Venue: {venue}")
        lines.append(f"Broker order ID: {fill['broker_order_id']}")
    if fill.get("filled_at"):
        lines.append(f"Reported filled at: {fill['filled_at']}")
    lines.append(f"Recorded at: {recorded_at}")
    lines.append(
        "Note: this is the submitter's report of an order/fill. Zambo did "
        "not witness the fill. Confirm it at the broker against the order "
        "ID, or on-chain against the transaction hash."
    )
    return "\n".join(lines)


def fill_evidence(fill: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Attach the fill reference as evidence. The evidence is the reference
    itself, submitted by the caller; submission is not independent
    witnessing, and the record says so."""
    if fill.get("tx_hash"):
        return [
            {
                "type": "onchain_tx",
                "data": fill["tx_hash"],
                "description": (
                    f"Submitter-reported transaction hash on "
                    f"{fill.get('network', 'the named chain')}. Check the "
                    "movement on a block explorer; the receipt binds the "
                    "claim to this hash."
                ),
            }
        ]
    return [
        {
            "type": "tool_call_log",
            "data": f"broker order {fill['broker_order_id']}",
            "description": (
                "Submitter-reported broker order ID"
                + (f" at {fill['broker']}" if fill.get("broker") else "")
                + ". Check it in the broker's own records."
            ),
        }
    ]


def _ref_dict(ref: ReceiptRef) -> Dict[str, Any]:
    return {"receipt_id": ref.id, "proof_url": ref.proof_url, "record_url": ref.record_url}


def certify(
    thesis: Dict[str, Any],
    fill: Dict[str, Any],
    executor_identity: str,
    receipt_visibility: str = "public",
    client: Optional[ZamboWriteClient] = None,
    recorded_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Run the certification. On an access refusal, returns a result with
    ``status: "access_required"`` and the door surfaced, plus any receipts
    already written under ``partial``. Never raises for the refusal."""
    if not fill.get("tx_hash") and not fill.get("broker_order_id"):
        raise ValueError(
            "fill must carry a broker_order_id, or a network + tx_hash: a "
            "fill record with no checkable reference reconciles nowhere."
        )
    if fill.get("tx_hash") and not fill.get("network"):
        raise ValueError("fill with a tx_hash must name its network")
    client = client or ZamboWriteClient(CertifierOptions())
    stamp = recorded_at or _now_iso()
    packet_id = uuid.uuid4().hex[:12]
    written: Dict[str, Any] = {}

    try:
        thesis_ref = client.secondary_receipt(
            output=build_thesis_output(thesis, stamp),
            claims={
                "task_description": (
                    f"Pre-trade thesis: {thesis['side']} {thesis['asset']}"
                    + (f" under strategy {thesis['strategy']}" if thesis.get("strategy") else "")
                ),
                "claimed_completed_at": stamp,
            },
            receipt_visibility=receipt_visibility,
        )
        written["thesis"] = _ref_dict(thesis_ref)

        fill_ref = client.secondary_receipt(
            output=build_fill_output(fill, thesis, thesis_ref.id, stamp),
            claims={
                "task_description": (
                    f"Reported fill for thesis receipt {thesis_ref.id}: "
                    f"{fill.get('side') or thesis['side']} "
                    f"{fill.get('asset') or thesis['asset']} (submitter-reported)"
                ),
                "claimed_completed_at": fill.get("filled_at") or stamp,
            },
            evidence=fill_evidence(fill),
            receipt_visibility=receipt_visibility,
        )
        written["fill"] = _ref_dict(fill_ref)

        journal: List[Dict[str, Any]] = []
        for event, ref, action in (
            (
                "thesis_recorded",
                thesis_ref,
                f"Thesis recorded for {thesis['asset']} ({thesis['side']})",
            ),
            (
                "fill_recorded",
                fill_ref,
                f"Fill reported for {fill.get('asset') or thesis['asset']}",
            ),
        ):
            jref = client.journal_log(
                job_id=f"tc-{packet_id}:{event}",
                executor_identity=executor_identity,
                action=action,
                metadata={"receipt_id": ref.id, "packet": PACKET_KIND},
                receipt_visibility=receipt_visibility,
            )
            journal.append({"event": event, **_ref_dict(jref)})
        written["journal"] = journal
    except ZamboAccessRequired as refusal:
        return {
            "status": "access_required",
            "access_door": refusal.door.to_dict(),
            "refused_tool": refusal.tool_name,
            "partial": written,
            "note": (
                "Certification did not complete: Zambo's record-keeping "
                "tools need work access (the free 72-hour trial or a pass). "
                "The door is surfaced exactly as Zambo returned it. This "
                "wrapper never creates a trial, never asks for an email, "
                "and never pays."
            ),
        }

    packet: Dict[str, Any] = {
        "packet": PACKET_KIND,
        "version": PACKET_VERSION,
        "standard": "AER-1, the open standard for AI agent execution receipts",
        "created_by": "zambo-trading-certifier 0.1.0",
        "created_at": stamp,
        "thesis": {**thesis, **written["thesis"]},
        "fill": {**fill, **written["fill"]},
        "journal": written["journal"],
        "honesty": {
            "records_are": (
                "Submitter-reported. Zambo received the reports; it did not "
                "run, observe, or witness any trade."
            ),
            "packet_proves": (
                "The saved records were not changed after they were saved. "
                "Verify free, with no key: recompute each receipt's SHA-256 "
                "digest over its canonical bytes and compare it to the "
                "digest committed on the receipt (verify_trade_record)."
            ),
            "packet_does_not_prove": (
                "That any fill happened, that returns were earned, or that "
                "a strategy works. Confirm the fill at the broker against "
                "the order ID, or on-chain against the transaction hash."
            ),
        },
    }
    packet["reconciliation_checklist"] = reconciliation_checklist(packet)
    return {"status": "certified", "packet": packet, "summary": summarize_packet(packet)}


def summarize_packet(packet: Dict[str, Any]) -> str:
    thesis = packet["thesis"]
    fill = packet["fill"]
    lines = [
        "ZAMBO TRADING TRACK RECORD PACKET (submitter-reported records)",
        f"Thesis: {thesis['side']} {thesis['asset']}"
        + (f" - {thesis['reasoning']}" if thesis.get("reasoning") else ""),
        f"  thesis receipt: {thesis['receipt_id']}",
        f"  verify: {thesis['proof_url']}",
        f"Fill (reported): {fill['quantity']} at {fill['price']}, mode {fill['mode']}",
    ]
    if fill.get("tx_hash"):
        lines.append(f"  reference: {fill.get('network', 'chain')} tx {fill['tx_hash']}")
    else:
        lines.append(f"  reference: broker order {fill['broker_order_id']}")
    lines += [
        f"  fill receipt: {fill['receipt_id']}",
        f"  verify: {fill['proof_url']}",
        "The packet proves the saved records were not changed. It does not",
        "prove the fill happened; confirm it at the broker or on-chain.",
    ]
    return "\n".join(lines)

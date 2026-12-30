import unittest

from mock_zambo import (
    CHECKOUT_URL,
    DAY_PASS_REQUEST_ID,
    FILL_ID,
    JOURNAL_FILL_ID,
    JOURNAL_THESIS_ID,
    THESIS_ID,
    MockZambo,
)

from zambo_trading_certifier.certifier import certify
from zambo_trading_certifier.client import CertifierOptions, ZamboWriteClient

THESIS = {
    "asset": "SOL",
    "side": "buy",
    "reasoning": "Breakout retest holding above the prior range high.",
    "intended_size": "1 SOL",
    "strategy": "example-v1",
}
CHAIN_FILL = {
    "quantity": "1 SOL",
    "price": "212.40 USD",
    "fees": "0.02 SOL",
    "mode": "paper",
    "network": "solana",
    "tx_hash": "5ExampleTxHashForTestsOnly1111111111111111111111111111",
}
BROKER_FILL = {
    "quantity": "10 shares",
    "price": "640.10 USD",
    "mode": "live",
    "broker": "Example Broker",
    "broker_order_id": "ORD-TEST-123",
}
STAMP = "2026-12-30T12:00:00Z"


def _client(mock):
    return ZamboWriteClient(CertifierOptions(opener=mock.opener, timeout_s=5))


class CertifyPacketTests(unittest.TestCase):
    def test_packet_assembly_chain_fill(self):
        mock = MockZambo()
        outcome = certify(THESIS, CHAIN_FILL, "test-agent", client=_client(mock), recorded_at=STAMP)
        self.assertEqual(outcome["status"], "certified")
        packet = outcome["packet"]
        self.assertEqual(packet["thesis"]["receipt_id"], THESIS_ID)
        self.assertEqual(packet["fill"]["receipt_id"], FILL_ID)
        self.assertEqual(packet["thesis"]["proof_url"], f"https://zambo.dev/r/{THESIS_ID}")
        self.assertEqual(
            packet["fill"]["record_url"], f"https://zambo.dev/api/receipts/{FILL_ID}"
        )
        journal = {entry["event"]: entry for entry in packet["journal"]}
        self.assertEqual(journal["thesis_recorded"]["receipt_id"], JOURNAL_THESIS_ID)
        self.assertEqual(journal["fill_recorded"]["receipt_id"], JOURNAL_FILL_ID)
        self.assertIn("packet_proves", packet["honesty"])
        self.assertTrue(
            any("On-chain" in step for step in packet["reconciliation_checklist"])
        )
        self.assertIn(THESIS_ID, outcome["summary"])

    def test_fill_record_binds_thesis_receipt_inside_hashed_text(self):
        mock = MockZambo()
        certify(THESIS, CHAIN_FILL, "test-agent", client=_client(mock), recorded_at=STAMP)
        secondary = [args for name, args in mock.calls if name == "secondary_receipt"]
        self.assertEqual(len(secondary), 2)
        fill_output = secondary[1]["output"]
        self.assertIn(f"Thesis receipt: {THESIS_ID}", fill_output)
        self.assertIn(CHAIN_FILL["tx_hash"], fill_output)
        evidence = secondary[1]["evidence"]
        self.assertEqual(evidence[0]["type"], "onchain_tx")
        self.assertEqual(evidence[0]["data"], CHAIN_FILL["tx_hash"])

    def test_broker_fill_evidence_and_checklist(self):
        mock = MockZambo()
        thesis = {**THESIS, "asset": "SPY", "side": "sell"}
        outcome = certify(thesis, BROKER_FILL, "test-agent", client=_client(mock), recorded_at=STAMP)
        packet = outcome["packet"]
        secondary = [args for name, args in mock.calls if name == "secondary_receipt"]
        evidence = secondary[1]["evidence"]
        self.assertEqual(evidence[0]["type"], "tool_call_log")
        self.assertIn("ORD-TEST-123", evidence[0]["data"])
        self.assertTrue(
            any("At the broker" in step for step in packet["reconciliation_checklist"])
        )

    def test_journal_retry_rule_operation_equals_job_id(self):
        mock = MockZambo()
        certify(THESIS, CHAIN_FILL, "test-agent", client=_client(mock), recorded_at=STAMP)
        journal_calls = [args for name, args in mock.calls if name == "journal_log"]
        self.assertEqual(len(journal_calls), 2)
        job_ids = {args["job_id"] for args in journal_calls}
        self.assertTrue(any(j.endswith(":thesis_recorded") for j in job_ids))
        self.assertTrue(any(j.endswith(":fill_recorded") for j in job_ids))
        for args in journal_calls:
            self.assertEqual(args["inputs"]["operation"], args["job_id"])
            self.assertEqual(args["executor_identity"], "test-agent")

    def test_fill_without_reference_is_refused_before_any_write(self):
        mock = MockZambo()
        bad_fill = {"quantity": "1", "price": "1", "mode": "paper"}
        with self.assertRaises(ValueError):
            certify(THESIS, bad_fill, "test-agent", client=_client(mock), recorded_at=STAMP)
        self.assertEqual(mock.calls, [])


class AccessRefusalTests(unittest.TestCase):
    def test_refusal_surfaces_the_door_and_charges_nothing(self):
        mock = MockZambo(mode="refuse")
        outcome = certify(THESIS, CHAIN_FILL, "test-agent", client=_client(mock), recorded_at=STAMP)
        self.assertEqual(outcome["status"], "access_required")
        door = outcome["access_door"]
        self.assertEqual(door["day_pass_request_id"], DAY_PASS_REQUEST_ID)
        self.assertEqual(door["day_pass_checkout_url"], CHECKOUT_URL)
        self.assertEqual(door["day_pass"], "$0.99 for 24 hours")
        self.assertEqual(door["zambo_pass"], "$29 for 30 days")
        self.assertEqual(door["lifetime"], "$250")
        self.assertEqual(outcome["partial"], {})
        # The refusal stopped the chain at the first write: exactly one call.
        self.assertEqual(len(mock.calls), 1)
        self.assertEqual(mock.calls[0][0], "secondary_receipt")


if __name__ == "__main__":
    unittest.main()

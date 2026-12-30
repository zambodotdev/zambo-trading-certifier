import base64
import copy
import json
import os
import unittest

from zambo_trading_certifier.verify import (
    extract_receipt_id,
    recompute_digest,
    verify_receipts,
)

FIXTURE_PATH = os.path.join(os.path.dirname(__file__), "fixtures", "receipt_1cb0828a.json")
REAL_ID = "1cb0828a-7da4-4b53-8b6e-fa4d5121c10a"


def load_fixture():
    with open(FIXTURE_PATH) as handle:
        return json.load(handle)


class RecomputeTests(unittest.TestCase):
    def test_real_receipt_matches(self):
        verdict = recompute_digest(load_fixture())
        self.assertEqual(verdict["receipt_id"], REAL_ID)
        self.assertEqual(verdict["status"], "match")
        self.assertEqual(verdict["expected_output_hash"], verdict["recomputed_output_hash"])
        self.assertEqual(verdict["provenance_class"], "EXECUTED BY ZAMBO")
        self.assertEqual(verdict["server_verification_status"], "commitment_matches")

    def test_tampered_record_fails_and_names_the_receipt(self):
        record = load_fixture()
        raw = bytearray(base64.b64decode(record["canonical_bytes"]))
        raw[10] ^= 0xFF  # flip every bit in one byte of the committed record
        record["canonical_bytes"] = base64.b64encode(bytes(raw)).decode("ascii")
        verdict = recompute_digest(record)
        self.assertEqual(verdict["status"], "mismatch")
        self.assertNotEqual(verdict["expected_output_hash"], verdict["recomputed_output_hash"])
        # The failure names the receipt it belongs to.
        self.assertIn(REAL_ID, verdict["detail"])
        self.assertEqual(verdict["receipt_id"], REAL_ID)

    def test_withheld_bytes_reported_honestly(self):
        record = load_fixture()
        record["canonical_bytes"] = None
        record["canonical_bytes_withheld_for_privacy"] = True
        verdict = recompute_digest(record)
        self.assertEqual(verdict["status"], "withheld")


class PacketVerifyTests(unittest.TestCase):
    def test_packet_roles_and_checklist(self):
        fixture = load_fixture()

        def fetcher(url):
            record = copy.deepcopy(fixture)
            record["id"] = url.rsplit("/", 1)[-1]
            return record

        packet = {
            "packet": "zambo-trading-track-record",
            "thesis": {"receipt_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"},
            "fill": {
                "receipt_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
                "network": "solana",
                "tx_hash": "5ExampleTxHash",
            },
            "journal": [],
        }
        # The fixture's committed digest covers its own canonical bytes; the
        # fetcher keeps those bytes, so both records recompute to a match
        # even under the packet's ids (digest is over bytes, not the id).
        verdict = verify_receipts(
            [packet["thesis"]["receipt_id"], packet["fill"]["receipt_id"]],
            packet=packet,
            fetcher=fetcher,
        )
        self.assertEqual(verdict["overall"], "match")
        roles = {r["receipt_id"]: r.get("role") for r in verdict["records"]}
        self.assertEqual(roles[packet["thesis"]["receipt_id"]], "thesis")
        self.assertEqual(roles[packet["fill"]["receipt_id"]], "fill")
        self.assertTrue(
            any("5ExampleTxHash" in step for step in verdict["reconciliation_checklist"])
        )
        self.assertIn("does_not_prove", verdict["honesty"])


class ExtractIdTests(unittest.TestCase):
    def test_extract_from_urls_and_bare_id(self):
        self.assertEqual(extract_receipt_id(REAL_ID), REAL_ID)
        self.assertEqual(extract_receipt_id(f"https://zambo.dev/r/{REAL_ID}"), REAL_ID)
        self.assertEqual(
            extract_receipt_id(f"https://zambo.dev/api/receipts/{REAL_ID}"), REAL_ID
        )
        self.assertIsNone(extract_receipt_id("not a receipt"))


if __name__ == "__main__":
    unittest.main()

"""zambo-trading-certifier: bind a trading agent's pre-trade thesis to its
reported fill in one AER-1 receipt chain, and verify any such record for
free.

Receipts follow AER-1, the open standard for AI agent execution receipts,
created by Brennan Zambo. A verifiable receipt proves the saved record has
not changed since it was saved. It does not prove the trade happened;
fills reconcile at the broker or on-chain.
"""

__version__ = "0.1.0"

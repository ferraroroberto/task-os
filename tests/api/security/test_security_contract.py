"""Remote-control security contract: this app's redirect, replay and ticket behaviour.

Contract: docs/ratchets/safety/security-ratchet.md ("Safe remote control"); the checks live in
fleet_ratchets.security_contract.

security-contract-exempt: replay: the app serves no webhook route; nothing accepts a signed, id-carrying delivery, so there is no delivery to replay
security-contract-exempt: ticket: the app serves no WebSocket route; the browser talks plain HTTP and polls, so there is no socket ticket to mint or redeem
"""

from __future__ import annotations

from fleet_ratchets.security_contract import assert_redirect_to_metadata_refused

from src.safe_outbound import OutboundRefused, fetch


def test_a_redirect_to_the_metadata_address_is_refused() -> None:
    # The one outbound path every URL the app is given goes through (the Notion importer, a
    # sibling-service call); loopback is allowed so the test's own first hop is reachable.
    assert_redirect_to_metadata_refused(lambda url: fetch(url, allow_loopback=True), refused=OutboundRefused)

"""Where the webapp listens and which certificate it serves — this app's inputs to the fleet rule.

The rule itself is the vendored ``src/remote_bind.py``: ``remote_access`` (on
unless ``config.json`` turns it off) with an owner password and token set binds
every interface over HTTPS, with the tailnet certificate when one is in
``webapp/certificates/{cert,key}.pem`` (``scripts/gen_tailscale_cert.py``, a real
Let's Encrypt leaf trusted by every device on the tailnet) and a self-signed
leaf it makes there otherwise (a phone opens it by the PC's IP after the
browser's Proceed). With no password it stays on loopback over plain HTTP. What
stays here is what only this app knows: the port, the password and token, the
tailnet leaf's renewal (``ensure_cert_fresh``, the generator's ``--check`` leg,
which no-ops a self-signed pair) and the name a window on this PC opens the page
by (``cert_hostname``).

``resolve_app_bind`` is the one decision both spawn points take — ``WebappManager``
under the tray and ``scripts/launcher.py webapp`` — and ``BIND_STATE_ENV``
carries the answer into the webapp process so Settings reports the bind it is
actually running on.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from src import remote_bind
from src.no_window import NO_WINDOW
from src.remote_bind import Bind
from src.settings.config import AppConfig

if TYPE_CHECKING:
    from cryptography import x509

logger = logging.getLogger(__name__)

PROJECT_ROOT = remote_bind.PROJECT_ROOT
CERT_DIR = remote_bind.CERT_DIR
CERT_FILE = CERT_DIR / remote_bind.CERT_NAME
KEY_FILE = CERT_DIR / remote_bind.KEY_NAME
GEN_SCRIPT = PROJECT_ROOT / "scripts" / "gen_tailscale_cert.py"
CHECK_TIMEOUT_S = 90.0  # a renewal round-trips to Let's Encrypt via tailscale
# The launcher hands the bind state it chose to the webapp it starts, which cannot re-resolve it:
# a resolve may make a certificate, and the answer must be the one the process is running on.
BIND_STATE_ENV = "TASKOS_BIND_STATE"


def cert_paths(project_root: Path | None = None) -> tuple[Path, Path] | None:
    """``(cert.pem, key.pem)`` when both exist under ``webapp/certificates/``."""
    root = project_root or PROJECT_ROOT
    cert = root / "webapp" / "certificates" / "cert.pem"
    key = root / "webapp" / "certificates" / "key.pem"
    if cert.exists() and key.exists():
        return cert, key
    return None


def cert_hostname() -> str | None:
    """The ``.ts.net`` DNS SAN of the served leaf — the URL other devices use.

    ``None`` when there is no pair, no ``.ts.net`` name in it, or the
    ``cryptography`` package (the generator's dependency) is unavailable.
    """
    pair = cert_paths()
    if pair is None:
        return None
    try:
        from cryptography import x509

        cert = x509.load_pem_x509_certificate(pair[0].read_bytes())
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        for name in san.value.get_values_for_type(x509.DNSName):
            if name.endswith(".ts.net"):
                return name
    except Exception as exc:  # noqa: BLE001 — a display convenience, never load-bearing
        logger.debug("cert_hostname: %s", exc)
    return None


def _names_host(cert: x509.Certificate, hostname: str) -> bool:
    """True when ``hostname`` is one of the certificate's DNS or IP alternative names."""
    from cryptography import x509

    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return False
    host = hostname.lower()
    if host in (str(ip) for ip in san.get_values_for_type(x509.IPAddress)):
        return True
    wildcard = "*." + host.partition(".")[2]
    return any(name.lower() in (host, wildcard) for name in san.get_values_for_type(x509.DNSName))


def served_pin(hostname: str, project_root: Path | None = None) -> str | None:
    """``sha256//<base64>`` of the served key when a client at ``hostname`` cannot verify it.

    That is a self-signed certificate, or one that does not name the address
    (the tailnet leaf opened on ``127.0.0.1``): such a client accepts this one
    key instead (curl's ``--pinnedpubkey``). ``None`` when the certificate
    verifies there, there is no pair, or it cannot be read.
    """
    pair = cert_paths(project_root)
    if pair is None:
        return None
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        cert = x509.load_pem_x509_certificate(pair[0].read_bytes())
        if cert.issuer != cert.subject and _names_host(cert, hostname):
            return None
        spki = cert.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    except (OSError, ValueError, ImportError) as exc:
        logger.warning("⚠️ https: cannot read the served certificate for its pin (%s)", exc)
        return None
    return "sha256//" + base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")


def ensure_cert_fresh(python: str | None = None) -> bool:
    """Run ``gen_tailscale_cert.py --check`` (auto-renew inside ~30 days).

    Returns ``True`` when the check ran cleanly (including the no-op cases),
    ``False`` when it could not run — logged, never raised: a cert problem must
    not keep the webapp from starting.
    """
    if not GEN_SCRIPT.exists():
        logger.warning("⚠️ https: %s missing — cert auto-renew skipped", GEN_SCRIPT)
        return False
    if cert_paths() is None:
        return True  # nothing to renew; the launcher logs the plain-HTTP fallback
    try:
        proc = subprocess.run(
            [python or sys.executable, str(GEN_SCRIPT), "--check"],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=CHECK_TIMEOUT_S,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("⚠️ https: cert --check did not run (%s) — continuing with the cert on disk", exc)
        return False
    for line in (proc.stdout or "").splitlines():
        if line.strip():
            logger.info("🔏 cert --check: %s", line.strip())
    if proc.returncode != 0:
        logger.warning("⚠️ https: cert --check exited %d: %s", proc.returncode, (proc.stderr or "").strip()[-400:])
        return False
    return True


def password_set(config: AppConfig) -> bool:
    """True when a sign-in can succeed from another device: the owner's password and the token it signs in with."""
    return bool(config.auth.owner_password_hash and config.auth.token)


def resolve_app_bind(config: AppConfig, python: str | None = None) -> Bind:
    """Where the app listens now: renews a tailnet leaf that is close to expiry, then asks the fleet rule."""
    if config.remote_access:
        ensure_cert_fresh(python)
    bind = remote_bind.resolve_bind(
        config.port, remote_access=config.remote_access, password_set=password_set(config)
    )
    logger.info("ℹ️ remote access: %s on %s:%d (%s)", bind.state, bind.host, bind.port, remote_bind.hint(bind.state))
    if config.remote_access and bind.state in (remote_bind.STATE_NO_PASSWORD, remote_bind.STATE_NO_CERT):
        logger.warning("⚠️ remote access is on but the app serves this PC only (%s): %s", bind.state, remote_bind.hint(bind.state))
    return bind


def running_bind_state() -> str | None:
    """The bind state this process was started on, ``None`` when it was not started by a launcher
    (a test, ``python -m app.webapp.serve`` by hand): unknown, never assumed."""
    return os.environ.get(BIND_STATE_ENV) or None

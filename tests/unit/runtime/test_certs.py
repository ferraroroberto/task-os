"""``src/web/certs.py`` — this app's inputs to the fleet bind rule (``src/remote_bind.py``).

Hermetic: the rule is called with a temp certificate folder and fixed names, so no
test makes a pair in the real ``webapp/certificates/`` or reads a real password.
"""

from __future__ import annotations

import functools
from pathlib import Path

import pytest

from src import remote_bind
from src.settings.config import AppConfig, AuthConfig
from src.web import certs

PASSWORD_HASH = "pbkdf2_sha256$1$synthetic$synthetic"


def _config(*, token: str = "t0ken-for-tests-only", password_hash: str = PASSWORD_HASH, remote_access: bool = True) -> AppConfig:
    return AppConfig(port=18448, remote_access=remote_access, auth=AuthConfig(token=token, password_hash=password_hash))


@pytest.fixture
def folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The rule pointed at a temp certificate folder; the tailnet renewal never runs."""
    real = remote_bind.resolve_bind
    monkeypatch.setattr(
        remote_bind, "resolve_bind", functools.partial(real, cert_dir=tmp_path, names=["127.0.0.1", "192.0.2.7"])
    )
    monkeypatch.setattr(certs, "ensure_cert_fresh", lambda _python=None: True)
    monkeypatch.setattr("src.password.stored_hash", lambda path=None: "")
    return tmp_path


def test_a_password_and_token_open_the_app_over_https_on_every_interface(folder: Path) -> None:
    bind = certs.resolve_app_bind(_config())
    assert (bind.host, bind.port, bind.state, bind.scheme) == ("0.0.0.0", 18448, remote_bind.STATE_SELF_SIGNED, "https")
    assert (bind.cert, bind.key) == (folder / "cert.pem", folder / "key.pem")
    assert bind.cert.is_file() and bind.key.is_file()


def test_a_self_signed_pair_is_reused_and_a_foreign_one_is_served_untouched(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    certs.resolve_app_bind(_config())
    made = (folder / "cert.pem").read_bytes()
    assert certs.resolve_app_bind(_config()).state == remote_bind.STATE_SELF_SIGNED
    assert (folder / "cert.pem").read_bytes() == made           # reused, not remade

    for name in ("cert.pem", "key.pem"):
        (folder / name).unlink()
    with monkeypatch.context() as other:                        # a leaf this rule did not make: a tailnet one
        other.setattr(remote_bind, "COMMON_NAME", "host.example.ts.net")
        remote_bind.create_self_signed(folder, ["192.0.2.7"])
    foreign = (folder / "cert.pem").read_bytes()
    assert certs.resolve_app_bind(_config()).state == remote_bind.STATE_TAILNET
    assert (folder / "cert.pem").read_bytes() == foreign


def test_no_password_stays_on_loopback_and_makes_no_certificate(folder: Path) -> None:
    bind = certs.resolve_app_bind(_config(password_hash=""))
    assert (bind.host, bind.state, bind.scheme) == ("127.0.0.1", remote_bind.STATE_NO_PASSWORD, "http")
    assert list(folder.iterdir()) == []


def test_a_password_without_the_token_it_signs_in_with_stays_on_loopback(folder: Path) -> None:
    assert certs.resolve_app_bind(_config(token="")).state == remote_bind.STATE_NO_PASSWORD
    assert not certs.password_set(_config(token=""))
    assert certs.password_set(_config())


def test_remote_access_off_is_loopback_over_http_whatever_is_set(folder: Path) -> None:
    bind = certs.resolve_app_bind(_config(remote_access=False))
    assert (bind.host, bind.state, bind.scheme) == ("127.0.0.1", remote_bind.STATE_OFF, "http")
    assert list(folder.iterdir()) == []


def test_the_tailnet_leaf_is_renewed_before_the_bind_only_with_remote_access_on(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    renewed: list[str | None] = []
    monkeypatch.setattr(certs, "ensure_cert_fresh", lambda python=None: renewed.append(python) or True)
    certs.resolve_app_bind(_config(), "py")
    certs.resolve_app_bind(_config(remote_access=False), "py")
    assert renewed == ["py"]


def test_the_bind_state_is_unknown_until_a_launcher_reports_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(certs.BIND_STATE_ENV, raising=False)
    assert certs.running_bind_state() is None
    monkeypatch.setenv(certs.BIND_STATE_ENV, remote_bind.STATE_TAILNET)
    assert certs.running_bind_state() == remote_bind.STATE_TAILNET

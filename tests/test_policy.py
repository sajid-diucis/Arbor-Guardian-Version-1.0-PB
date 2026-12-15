from __future__ import annotations

import re

import pytest

from app.policy import (
    GatePolicy,
    GatePolicyError,
    compute_policy_hash,
    generate_keypair,
    sign_policy,
    verify_policy,
)


def test_policy_hash_shape_and_stability() -> None:
    assert compute_policy_hash() == compute_policy_hash()
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", compute_policy_hash())


def test_sign_verify_roundtrip() -> None:
    private_pem, public_pem = generate_keypair()
    signature = sign_policy(private_pem)
    assert verify_policy(public_pem, signature)
    assert not verify_policy(public_pem, "00" * 64)


def test_gate_policy_enforce_and_parity() -> None:
    private_pem, public_pem = generate_keypair()
    praw = dict(
        expected_hash=compute_policy_hash(),
        public_key_pem=public_pem,
        signature_hex=sign_policy(private_pem),
        require_signature=True,
    )
    GatePolicy(**praw).enforce()
    GatePolicy(**praw).enforce()

    with pytest.raises(GatePolicyError):
        GatePolicy(
            expected_hash="sha256:" + "0" * 64,
            public_key_pem=public_pem,
            signature_hex=sign_policy(private_pem),
            require_signature=True,
        ).enforce()

    with pytest.raises(GatePolicyError):
        GatePolicy(
            expected_hash=compute_policy_hash(),
            public_key_pem=public_pem,
            signature_hex="00" * 64,
            require_signature=True,
        ).enforce()

from __future__ import annotations

import base64

from app.policy import compute_policy_hash, generate_keypair, sign_policy

private_pem, public_pem = generate_keypair()
signature_hex = sign_policy(private_pem)
public_pem_b64 = base64.b64encode(public_pem.encode("utf-8")).decode("ascii")

print("# Arbor Guardian policy key material (source .env)")
print(f"SAFETY_POLICY_HASH={compute_policy_hash()}")
print(f"SAFETY_POLICY_PUBLIC_KEY_PEM_B64={public_pem_b64}")
print(f"SAFETY_POLICY_SIGNATURE_HEX={signature_hex}")
print("SAFETY_POLICY_REQUIRE_SIGNATURE=true")

"""
Ed25519 Cryptographic Manifest Signing & Offline Verification (Step 6).

Provides keypair generation, canonical manifest signing (excluding the signature
envelope itself), and zero-network offline signature verification compatible with
the `agd verify <bundle.zip>` CLI.
"""

from __future__ import annotations

import base64
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import os
from typing import Any, Dict, Optional, Tuple, Union

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from app.reporting.manifest import canonicalize_json


def generate_ed25519_keypair() -> Tuple[bytes, bytes]:
    """Generates a fresh Ed25519 `(private_key_pem, public_key_pem)` tuple."""
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    pub_pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return priv_pem, pub_pem


def load_ed25519_private_key(source: Union[bytes, str]) -> Ed25519PrivateKey:
    """Loads an Ed25519 private key from PEM bytes, PEM string, or file path."""
    raw = _read_key_material(source)
    key = serialization.load_pem_private_key(raw, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Provided private key is not an Ed25519 private key.")
    return key


def load_ed25519_public_key(source: Union[bytes, str]) -> Ed25519PublicKey:
    """Loads an Ed25519 public key from PEM bytes, PEM string, or file path."""
    raw = _read_key_material(source)
    key = serialization.load_pem_public_key(raw)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Provided public key is not an Ed25519 public key.")
    return key


def _read_key_material(source: Union[bytes, str]) -> bytes:
    if isinstance(source, bytes):
        return source
    if os.path.exists(source) and os.path.isfile(source):
        with open(source, "rb") as f:
            return f.read()
    return source.encode("utf-8")


def compute_public_key_fingerprint(public_key: Union[Ed25519PublicKey, bytes, str]) -> str:
    """Computes deterministic SHA-256 hex fingerprint over canonical SubjectPublicKeyInfo DER bytes."""
    if isinstance(public_key, (bytes, str)):
        pub = load_ed25519_public_key(public_key)
    else:
        pub = public_key
    der_bytes = pub.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    return hashlib.sha256(der_bytes).hexdigest()


def canonical_manifest_signing_bytes(manifest_data: Dict[str, Any]) -> bytes:
    """
    Produces canonical UTF-8 compact JSON bytes over manifest contents excluding `signature`,
    ensuring signature verification is independent of JSON formatting inside the archive.
    """
    unsigned = {k: v for k, v in manifest_data.items() if k != "signature"}
    return canonicalize_json(unsigned, pretty=False)


def sign_manifest_ed25519(
    manifest_data: Dict[str, Any],
    private_key: Optional[Union[Ed25519PrivateKey, bytes, str]] = None,
) -> Tuple[Dict[str, Any], bytes]:
    """
    Signs a canonicalized audit manifest using Ed25519 and embeds a `signature` block.
    Returns `(signed_manifest_dict, public_key_pem_bytes)`.
    """
    if private_key is None:
        priv_pem, pub_pem = generate_ed25519_keypair()
        priv_obj = load_ed25519_private_key(priv_pem)
    elif isinstance(private_key, Ed25519PrivateKey):
        priv_obj = private_key
        pub_pem = priv_obj.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    else:
        priv_obj = load_ed25519_private_key(private_key)
        pub_pem = priv_obj.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )

    signed_manifest = deepcopy(manifest_data)
    payload_bytes = canonical_manifest_signing_bytes(signed_manifest)
    sig_bytes = priv_obj.sign(payload_bytes)
    pub_fp = compute_public_key_fingerprint(pub_pem)

    signed_manifest["signature"] = {
        "signature_alg": "Ed25519",
        "public_key_fingerprint": pub_fp,
        "signed_at": datetime.now(timezone.utc).isoformat(),
        "signature_b64": base64.b64encode(sig_bytes).decode("ascii"),
        "public_key_pem": pub_pem.decode("utf-8"),
    }
    return signed_manifest, pub_pem


def verify_manifest_ed25519(
    manifest_data: Dict[str, Any],
    public_key: Optional[Union[Ed25519PublicKey, bytes, str]] = None,
) -> Dict[str, Any]:
    """
    Verifies the embedded Ed25519 signature of an audit manifest completely offline.
    When `public_key` is explicitly supplied (e.g. via `--pubkey`), enforces key pinning
    against both the embedded fingerprint and cryptographic signature.
    """
    sig_block = manifest_data.get("signature")
    if not isinstance(sig_block, dict):
        return {
            "signature_present": False,
            "signature_valid": False,
            "error": "Manifest does not contain an Ed25519 'signature' block.",
        }

    alg = sig_block.get("signature_alg")
    if alg != "Ed25519":
        return {
            "signature_present": True,
            "signature_valid": False,
            "signature_alg": alg,
            "error": f"Unsupported signature algorithm '{alg}'. Expected 'Ed25519'.",
        }

    sig_b64 = sig_block.get("signature_b64")
    declared_fp = sig_block.get("public_key_fingerprint")
    signed_at = sig_block.get("signed_at")
    if not sig_b64 or not declared_fp:
        return {
            "signature_present": True,
            "signature_valid": False,
            "signature_alg": alg,
            "error": "Malformed signature block: missing 'signature_b64' or 'public_key_fingerprint'.",
        }

    try:
        if public_key is not None:
            pub_obj = (
                public_key
                if isinstance(public_key, Ed25519PublicKey)
                else load_ed25519_public_key(public_key)
            )
            actual_fp = compute_public_key_fingerprint(pub_obj)
            if actual_fp != declared_fp:
                return {
                    "signature_present": True,
                    "signature_valid": False,
                    "signature_alg": alg,
                    "public_key_fingerprint": declared_fp,
                    "expected_fingerprint": actual_fp,
                    "error": (
                        f"Public key fingerprint mismatch: supplied key ({actual_fp[:16]}...) "
                        f"does not match manifest signer ({declared_fp[:16]}...)."
                    ),
                }
        else:
            embedded_pem = sig_block.get("public_key_pem")
            if not embedded_pem:
                return {
                    "signature_present": True,
                    "signature_valid": False,
                    "signature_alg": alg,
                    "public_key_fingerprint": declared_fp,
                    "error": "No public key provided and no embedded 'public_key_pem' present in manifest.",
                }
            pub_obj = load_ed25519_public_key(embedded_pem)
            actual_fp = compute_public_key_fingerprint(pub_obj)
            if actual_fp != declared_fp:
                return {
                    "signature_present": True,
                    "signature_valid": False,
                    "signature_alg": alg,
                    "public_key_fingerprint": declared_fp,
                    "error": "Embedded public key does not match declared 'public_key_fingerprint'.",
                }

        sig_bytes = base64.b64decode(sig_b64.encode("ascii"), validate=True)
        payload_bytes = canonical_manifest_signing_bytes(manifest_data)
        pub_obj.verify(sig_bytes, payload_bytes)
        return {
            "signature_present": True,
            "signature_valid": True,
            "signature_alg": "Ed25519",
            "public_key_fingerprint": actual_fp,
            "signed_at": signed_at,
        }
    except InvalidSignature:
        return {
            "signature_present": True,
            "signature_valid": False,
            "signature_alg": alg,
            "public_key_fingerprint": declared_fp,
            "signed_at": signed_at,
            "error": "Ed25519 signature verification failed: manifest payload was tampered or wrong key.",
        }
    except Exception as exc:
        return {
            "signature_present": True,
            "signature_valid": False,
            "signature_alg": alg,
            "public_key_fingerprint": declared_fp,
            "error": f"Ed25519 verification error: {exc}",
        }

"""Cryptographic Digital Signatures for PDF Reports & Manifests (Phase 7.4).

Governing Specifications:
- RFC 8032 (Edwards-Curve Digital Signature Algorithm - Ed25519)
- NASA SP-8000 / ISO 17025 Section 7.8 (Formal Non-Repudiation for Metrology Reports)
- Master Production Readiness Checklist Phase 7.4
"""

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger("astro_test.reporting.digital_signature")


class DigitalSignatureRecord(BaseModel):
    """
    Cryptographic signature envelope guaranteeing non-repudiation and tamper detection.
    Binds the PDF document's SHA-256 content digest to the lead engineer's public key.
    """
    report_sha256: str = Field(..., description="SHA-256 hash of the signed PDF file")
    signer_name: str = Field(..., description="Full name or handle of authorized engineer")
    signer_role: str = Field(..., description="Engineering authority tier (e.g. Lead Test Director)")
    signature_algorithm: str = Field(default="Ed25519", description="Asymmetric signature algorithm")
    public_key_hex: str = Field(..., description="Ed25519 32-byte public key in hexadecimal")
    signature_hex: str = Field(..., description="Ed25519 64-byte signature in hexadecimal")
    signed_at_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="UTC timestamp of signature generation",
    )

    model_config = ConfigDict(frozen=True)


class DigitalSignatureService:
    """
    Provides asymmetric Ed25519 key generation, document signing, and signature verification
    to certify PDF reports against tampering or unauthorized post-test modification.
    """

    @staticmethod
    def generate_keypair() -> tuple[str, str]:
        """
        Generates a new RFC 8032 Ed25519 key pair.
        Returns: (private_key_hex, public_key_hex).
        """
        private_key = ed25519.Ed25519PrivateKey.generate()
        public_key = private_key.public_key()

        from cryptography.hazmat.primitives import serialization
        priv_bytes = private_key.private_bytes_raw()
        pub_bytes = public_key.public_bytes_raw()

        return priv_bytes.hex(), pub_bytes.hex()

    @classmethod
    def sign_pdf_bytes(
        cls,
        pdf_bytes: bytes,
        private_key_hex: str,
        signer_name: str = "Lead Test Director",
        signer_role: str = "TEST_DIRECTOR",
    ) -> DigitalSignatureRecord:
        """
        Signs the SHA-256 digest of PDF document bytes using an Ed25519 private key.
        """
        doc_hash = hashlib.sha256(pdf_bytes).hexdigest()
        priv_bytes = bytes.fromhex(private_key_hex)
        private_key = ed25519.Ed25519PrivateKey.from_private_bytes(priv_bytes)
        public_key = private_key.public_key()
        pub_hex = public_key.public_bytes_raw().hex()

        # Sign the 32-byte binary digest of the PDF
        digest_bytes = bytes.fromhex(doc_hash)
        signature_bytes = private_key.sign(digest_bytes)
        sig_hex = signature_bytes.hex()

        record = DigitalSignatureRecord(
            report_sha256=doc_hash,
            signer_name=signer_name,
            signer_role=signer_role,
            signature_algorithm="Ed25519",
            public_key_hex=pub_hex,
            signature_hex=sig_hex,
            signed_at_utc=datetime.now(timezone.utc).isoformat(),
        )

        logger.info(
            "Signed PDF document (SHA-256: %s) by '%s' with Ed25519 key: %s...",
            doc_hash[:12],
            signer_name,
            pub_hex[:12],
        )
        return record

    @classmethod
    def sign_pdf_file(
        cls,
        pdf_path: str | Path,
        private_key_hex: str,
        signer_name: str = "Lead Test Director",
        signer_role: str = "TEST_DIRECTOR",
    ) -> DigitalSignatureRecord:
        """Reads a PDF file from disk and produces an authenticating digital signature record."""
        path = Path(pdf_path)
        if not path.is_file():
            raise FileNotFoundError(f"PDF file not found for signing: {path}")

        pdf_bytes = path.read_bytes()
        record = cls.sign_pdf_bytes(
            pdf_bytes=pdf_bytes,
            private_key_hex=private_key_hex,
            signer_name=signer_name,
            signer_role=signer_role,
        )

        # Store envelope alongside PDF file (<pdf_name>.sig.json)
        sig_file = path.with_suffix(".pdf.sig.json")
        with open(sig_file, "w", encoding="utf-8") as f:
            json.dump(record.model_dump(), f, indent=2)

        logger.info("Saved digital signature envelope: %s", sig_file)
        return record

    @staticmethod
    def verify_signature(pdf_bytes: bytes, record: DigitalSignatureRecord) -> bool:
        """
        Verifies that the PDF bytes match the record's SHA-256 hash and that the Ed25519
        signature is mathematically authentic.
        Returns True if authentic, False if tampered or invalid.
        """
        try:
            # 1. Verify content SHA-256 matches
            actual_hash = hashlib.sha256(pdf_bytes).hexdigest()
            if actual_hash.lower() != record.report_sha256.lower():
                logger.warning(
                    "Signature verification failed: document SHA-256 mismatch (expected %s, actual %s)",
                    record.report_sha256[:12],
                    actual_hash[:12],
                )
                return False

            # 2. Verify asymmetric Ed25519 signature
            pub_bytes = bytes.fromhex(record.public_key_hex)
            sig_bytes = bytes.fromhex(record.signature_hex)
            digest_bytes = bytes.fromhex(record.report_sha256)

            public_key = ed25519.Ed25519PublicKey.from_public_bytes(pub_bytes)
            public_key.verify(sig_bytes, digest_bytes)
            logger.info("Ed25519 digital signature verified authentic for '%s'", record.signer_name)
            return True

        except (InvalidSignature, ValueError) as exc:
            logger.warning("Cryptographic signature verification rejected: %s", exc)
            return False

    @classmethod
    def verify_file_signature(cls, pdf_path: str | Path, record: DigitalSignatureRecord) -> bool:
        """Verifies an on-disk PDF file against its digital signature record."""
        path = Path(pdf_path)
        if not path.is_file():
            logger.warning("PDF file not found for verification: %s", path)
            return False
        return cls.verify_signature(path.read_bytes(), record)

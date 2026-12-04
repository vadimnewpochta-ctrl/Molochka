"""Генерация самоподписанного сертификата для HTTPS (без внешних утилит).

Создаёт deploy/certs/milk.crt (PEM) и deploy/certs/milk.key (PKCS#8, PEM).
Запуск:  python deploy/gen_cert.py
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

OUT = Path(__file__).resolve().parent / "certs"
COMMON_NAME = "milk.local"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    crt_path = OUT / "milk.crt"
    key_path = OUT / "milk.key"

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "BY"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Сморгонские молочные продукты"),
        x509.NameAttribute(NameOID.COMMON_NAME, COMMON_NAME),
    ])

    san = x509.SubjectAlternativeName([
        x509.DNSName(COMMON_NAME),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ])

    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=825))
        .add_extension(san, critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ))
    crt_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    print(f"Сертификат: {crt_path}")
    print(f"Ключ:       {key_path}")
    print("Срок действия: 825 дней")
    print("Запуск HTTPS: powershell -ExecutionPolicy Bypass -File deploy\\run_https.ps1")
    return 0


if __name__ == "__main__":
    sys.exit(main())

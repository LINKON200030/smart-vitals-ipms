# Smart Vitals IPMS - CMS22301 Intelligent Systems
# Author: Shahadat Hossain | Student ID: 98165624 | BSc Computer Science, Ravensbourne University London
"""One-time setup before `docker compose up`: random secrets, TLS certificates and MQTT logins.

    python scripts/setup.py

Writes .env and secrets/ (both git-ignored). Nothing secret is committed to the repository.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "secrets"
PATIENTS = 12


def key_and_cert(cn, issuer_key=None, issuer_cert=None, ca=False, sans=()):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    now = datetime.now(timezone.utc)
    b = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer_cert.subject if issuer_cert else name)
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if sans:
        b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(s) for s in sans]), critical=False)
    cert = b.sign(issuer_key or key, hashes.SHA256())
    return key, cert


def pem_key(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                             serialization.NoEncryption())


def main():
    env = ROOT / ".env"
    if env.exists():
        print(".env already exists: delete it and secrets/ to start again")
        return
    (OUT / "certs").mkdir(parents=True, exist_ok=True)
    (OUT / "mqtt").mkdir(parents=True, exist_ok=True)
    ca_key, ca = key_and_cert("Smart Vitals demo CA", ca=True)
    srv_key, srv = key_and_cert("broker", ca_key, ca, sans=("broker", "localhost"))
    (OUT / "certs" / "ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (OUT / "certs" / "server.crt").write_bytes(srv.public_bytes(serialization.Encoding.PEM))
    (OUT / "certs" / "server.key").write_bytes(pem_key(srv_key))

    mqtt_secret = secrets.token_hex(24)
    pw = lambda name: hmac.new(mqtt_secret.encode(), name.encode(), hashlib.sha256).hexdigest()[:32]  # noqa: E731
    users = ["ingest"] + [f"P{i + 1:03d}" for i in range(PATIENTS)]
    (OUT / "mqtt" / "passwd").write_text("".join(f"{u}:{pw(u)}\n" for u in users), newline="\n")
    (OUT / "mqtt" / "acl").write_text((ROOT / "broker" / "acl").read_text(), newline="\n")

    demo = {u: secrets.token_urlsafe(9) for u in ("PATEL", "JONES", "ONCALL", "ADMIN")}
    env.write_text("\n".join([
        f"POSTGRES_PASSWORD={secrets.token_hex(16)}", f"JWT_SECRET={secrets.token_hex(32)}",
        f"SERVICE_KEY={secrets.token_hex(24)}", f"MQTT_SECRET={mqtt_secret}", f"DEMO_PATIENTS={PATIENTS}",
        *[f"DEMO_PW_{u}={p}" for u, p in demo.items()],
        "SECONDS_PER_MINUTE=1", "EPISODE_AT=5", "OUTAGE_AT=40", "OUTAGE_MINUTES=10",
        "SEAM=adapter", "REFRESH_SECONDS=10", "APP2_EVERY=4", "SILENT_PATIENT=P006", "SILENT_AT=30", ""]), newline="\n")
    print("Created .env and secrets/. Demo logins for the dashboard (http://localhost:8501):")
    for user, key in (("dr.patel", "PATEL"), ("dr.jones", "JONES"), ("oncall", "ONCALL"), ("admin", "ADMIN")):
        print(f"  {user:9s} {demo[key]}")
    print("Now run:  docker compose up --build")


if __name__ == "__main__":
    main()

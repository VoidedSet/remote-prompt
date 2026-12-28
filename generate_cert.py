"""Create a self-signed HTTPS certificate for local development and private pairing."""
import ipaddress
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

path = Path(os.environ.get("REMOTE_PROMPT_DATA", Path.home() / ".remote-prompt")) / "bridge.pem"
path.parent.mkdir(parents=True, exist_ok=True)
try:
    os.chmod(path.parent, 0o700)
except OSError:
    pass
key = ec.generate_private_key(ec.SECP256R1())
now = datetime.now(timezone.utc)
subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Remote Prompt local bridge")])
cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=3650)).add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False).sign(key, hashes.SHA256()))
pem = cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
fd, name = tempfile.mkstemp(dir=path.parent, prefix="bridge-", suffix=".tmp")
try:
    with os.fdopen(fd, "wb") as output:
        output.write(pem)
    os.replace(name, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
finally:
    if os.path.exists(name):
        os.unlink(name)
print(f"Created {path}. Import ONLY the public certificate on your phone; keep the private key on this laptop.")
print("This development certificate covers localhost only, not a Tailscale DNS name.")

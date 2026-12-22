"""Finds this computer's list of trusted certificates."""

import os
from pathlib import Path

from private_errors import SafeError

# Debian and Ubuntu, Fedora, then macOS and Alpine.
USUAL_PLACES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/cert.pem",
)


def trusted_certificates() -> str:
    """Return the path of the list. Our Python and Postgres driver look in other places."""
    for place in (os.environ.get("SSL_CERT_FILE"), *USUAL_PLACES):
        if place and Path(place).is_file():
            return place
    raise SafeError("No list of trusted certificates was found. Set SSL_CERT_FILE to its path.")

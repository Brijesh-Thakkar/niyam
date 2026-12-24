"""Builds pgvector for this computer's processor: `make pgvector`.

The one in the pixeltable-pgserver package was compiled for processors with AVX-512. On others,
Postgres stops with "illegal instruction" at the first distance between two vectors. So this builds
the version that CI uses, without options for one kind of processor, into .cache/pgvector/, and
``local_postgres`` uses it from there. It needs gcc and make, and changes nothing outside the
repository.
"""

import hashlib
import io
import shutil
import ssl
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from certificates import trusted_certificates
from local_postgres import PGVECTOR, program

VERSION = "0.8.7"
SOURCE = f"https://github.com/pgvector/pgvector/archive/refs/tags/v{VERSION}.tar.gz"
SHA256 = "cac0b10c360f05b2d521200105ba3697e773d4cd3731f5a915a7e37ebe0bea85"


def unpack(archive: bytes, folder: Path) -> Path:
    """Check the hash, unpack, and return the folder with the source."""
    if hashlib.sha256(archive).hexdigest() != SHA256:
        raise RuntimeError("the download isn't the pgvector that we expect. Nothing was built")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as files:
        files.extractall(folder, filter="data")
    return folder / f"pgvector-{VERSION}"


def build(source: Path, target: Path) -> None:
    """Compile, then replace the folder that the server reads."""
    command = ["make", "-j4", "OPTFLAGS=", f"PG_CONFIG={program('pg_config')}"]
    done = subprocess.run(  # noqa: S603 - fixed arguments
        command, cwd=source, capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise RuntimeError(f"pgvector didn't compile:\n{done.stderr[-2000:]}")
    extension = target / "extension"
    shutil.rmtree(target, ignore_errors=True)
    extension.mkdir(parents=True)
    shutil.copy(source / "vector.so", target)
    for file in (source / "vector.control", *source.glob("sql/vector--*.sql")):
        shutil.copy(file, extension)


def main() -> int:
    """Download, check, compile."""
    context = ssl.create_default_context(cafile=trusted_certificates())
    with urlopen(SOURCE, timeout=60, context=context) as reply:
        archive = reply.read()
    with TemporaryDirectory() as folder:
        try:
            build(unpack(archive, Path(folder)), PGVECTOR)
        except RuntimeError as error:
            print(f"PROBLEM: {error}")
            return 1
    print(f"pgvector {VERSION} is ready in .cache/pgvector")
    return 0


if __name__ == "__main__":
    sys.exit(main())

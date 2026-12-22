"""Look for files that must not be in the API's image (SEC-25).

Give it the names of the image's files, one per line:

    docker export <container> | tar -t | python apps/api/devtools/image_files.py
"""

import re
import sys
from collections.abc import Iterable

# A name that ends with a slash is a folder. Some packages have a harmless folder called gcc.
FORBIDDEN = {
    "uv": r"/uvx?$",
    "pip": r"/pip[\d.]*$|/pip(-[\d.]+\.dist-info)?/|/pip-[^/]*\.whl$",
    "a compiler": r"/([^/]*-)?(gcc|g\+\+|cc|c\+\+|clang)(-[\d.]+)?$",
    "tests or devtools": r"/(tests|devtools)/|/conftest\.py$",
    "a .env file": r"/\.(env|dev\.vars)[^/]*$",
}
# Every image of the API has this. Without it, the list is not what we think it is.
EXPECTED = "/niyam_api/app.py"


def problems(names: Iterable[str]) -> list[str]:
    """Return one line for each forbidden file."""
    files = ["/" + name.strip().removeprefix("./").removeprefix("/") for name in names]
    found = [
        f"{kind}: {file}"
        for file in files
        for kind, pattern in FORBIDDEN.items()
        if re.search(pattern, file)
    ]
    if not any(file.endswith(EXPECTED) for file in files):
        found.append(f"this is not the API's image: it has no {EXPECTED}")
    return found


def main() -> int:
    """Check the names on standard input."""
    found = problems(sys.stdin)
    print("\n".join(found) if found else "The image has none of the forbidden files.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())

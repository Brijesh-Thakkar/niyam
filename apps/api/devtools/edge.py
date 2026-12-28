"""Sign in to Cloudflare, sign out, and deploy the site: `make deploy-edge API_ORIGIN=https://...`.

wrangler gets EDGE_SIGNING_KEY and the two Turnstile keys from the secrets file, through its
standard input. So a key is never in the list of running commands, in the output, or in a file that
this makes.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

from addresses import https_origin
from niyam_api.settings import EXAMPLE_SIGNING_KEY
from niyam_api.signing import MIN_KEY_BYTES
from private_errors import PrivateErrors, SafeError
from secrets_file import MissingValueError, read, secrets_path
from wrangler import EDGE, wrangler_command, wrangler_environment

# The Cloudflare login is as good as a password for the site, so it stays out of the repository.
# It has a folder of its own, so that signing out here doesn't touch other projects.
LOGIN_FOLDER = Path.home() / ".config" / "niyam" / "wrangler"
# Just enough to deploy a Worker: know the account, and change Workers.
SCOPES = ("account:read", "user:read", "workers_scripts:write")
TURNSTILE = ("TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY")
# Real keys start with 0x. Cloudflare's test keys let everyone through, and the Worker refuses them.
TURNSTILE_KEY = re.compile(r"0x[\w-]{20,100}", re.ASCII)


def signing_key() -> str:
    """Read the key, and refuse one that the Worker would refuse too."""
    key = read(secrets_path(), "EDGE_SIGNING_KEY")
    try:
        is_strong = len(bytes.fromhex(key)) >= MIN_KEY_BYTES and key != EXAMPLE_SIGNING_KEY
    except ValueError:
        is_strong = False
    if not is_strong:
        raise SafeError("EDGE_SIGNING_KEY in the secrets file is not a strong key in hex.")
    return key


def turnstile_keys() -> dict[str, str]:
    """Read both keys of the widget. With neither, the site works but takes no questions."""
    file, found = secrets_path(), {}
    for name in TURNSTILE:
        try:
            found[name] = read(file, name)
        except MissingValueError:
            continue
        if not TURNSTILE_KEY.fullmatch(found[name]):
            raise SafeError(f"{name} in the secrets file isn't a real Turnstile key.")
    if len(found) == 1:
        raise SafeError(f"The secrets file needs both {' and '.join(TURNSTILE)}, or neither.")
    if not found:
        print(f"No {' and '.join(TURNSTILE)}, so this deployment doesn't change them.")
        print("If the Worker has never had them, the site takes no questions.", flush=True)
    return found


def deploy(*, dry_run: bool, extra: Sequence[str] = ()) -> int:
    """Deploy the Worker and the built page. A dry run checks everything and sends nothing."""
    origin = https_origin("API_ORIGIN")
    secrets = {"EDGE_SIGNING_KEY": signing_key(), **turnstile_keys()}
    if not dry_run:
        return _run_deploy(LOGIN_FOLDER, origin, secrets, extra)
    with TemporaryDirectory() as folder:
        # An empty folder, so a dry run can't even use the login.
        options = ["--dry-run", f"--outdir={folder}/bundle", *extra]
        return _run_deploy(Path(folder), origin, secrets, options)


def _run_deploy(home: Path, origin: str, secrets: Mapping[str, str], options: Sequence[str]) -> int:
    environment = wrangler_environment(home)
    if account := os.environ.get("CLOUDFLARE_ACCOUNT_ID"):  # only for a login with several accounts
        environment["CLOUDFLARE_ACCOUNT_ID"] = account
    command = [
        *wrangler_command(),
        "deploy",
        f"--var=API_ORIGIN:{origin}",
        "--secrets-file=/dev/stdin",
        "--env-file=/dev/null",  # ignore any .dev.vars or .env file
        *options,
    ]
    with subprocess.Popen(  # noqa: S603 - fixed program, checked address
        command,
        cwd=EDGE,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        assert process.stdin is not None  # noqa: S101 - for the type checker
        assert process.stdout is not None  # noqa: S101
        # If wrangler stops before it reads the key, its output says why.
        with suppress(BrokenPipeError):
            process.stdin.write(json.dumps(secrets))
            process.stdin.close()
        for line in process.stdout:
            # wrangler hides secrets itself. This is for the day that it doesn't.
            for value in secrets.values():
                line = line.replace(value, "[hidden]")
            print(line, end="", flush=True)
    return process.returncode


def _with_login(*arguments: str) -> int:
    LOGIN_FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    LOGIN_FOLDER.chmod(0o700)
    return subprocess.run(  # noqa: S603 - fixed program and arguments
        [*wrangler_command(), *arguments],
        cwd=EDGE,
        env=wrangler_environment(LOGIN_FOLDER),
        check=False,
    ).returncode


def main(arguments: Sequence[str]) -> int:
    """Run one command: login, logout or deploy."""
    with PrivateErrors():
        match list(arguments):
            case ["login"]:
                # It prints a link to open. Starting a browser would need the user's whole
                # environment.
                return _with_login("login", "--browser=false", "--scopes", *SCOPES)
            case ["logout"]:
                return _with_login("logout")
            case ["deploy"]:
                dry_run = os.environ.get("DRY_RUN", "")
                if dry_run not in {"", "1"}:
                    raise SafeError("DRY_RUN must be 1, or not set at all.")
                return deploy(dry_run=dry_run == "1")
    print("Use one of: login, logout, deploy", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

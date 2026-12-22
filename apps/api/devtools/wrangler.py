"""How this repository starts its own copy of wrangler, Cloudflare's command line tool."""

import shutil
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[3]
EDGE = REPOSITORY / "apps" / "edge"
WRANGLER = REPOSITORY / "node_modules" / "wrangler" / "bin" / "wrangler.js"


def _node() -> str:
    node = shutil.which("node")
    if node is None:
        raise RuntimeError("Node is not installed. See the README.")
    return node


def wrangler_command() -> list[str]:
    """Return the start of every command."""
    return [_node(), str(WRANGLER)]


def wrangler_environment(home: Path) -> dict[str, str]:
    """A small environment, so that no other Cloudflare login or token of the user is in it."""
    return {
        "PATH": str(Path(_node()).parent),
        "HOME": str(home),
        "TMPDIR": str(home),
        "XDG_CONFIG_HOME": str(home),
        "XDG_CACHE_HOME": str(home),
        "WRANGLER_CACHE_DIR": str(home / "cache"),
        "WRANGLER_LOG_PATH": str(home / "logs"),
        "WRANGLER_REGISTRY_PATH": str(home / "registry"),
        "WRANGLER_SEND_METRICS": "false",
        "WRANGLER_SEND_ERROR_REPORTS": "false",
        "WRANGLER_HIDE_BANNER": "true",
        # Don't ask Cloudflare for a sample of what it knows about a visitor.
        "CLOUDFLARE_CF_FETCH_ENABLED": "false",
        # Local pages for looking into the Worker and its requests. We don't use them.
        "X_LOCAL_EXPLORER": "false",
        "X_LOCAL_OBSERVABILITY": "false",
    }

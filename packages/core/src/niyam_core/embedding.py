"""The embedding model that a release is made with, and that the API must use (RET-03, RET-04)."""

BGE_M3 = "@cf/baai/bge-m3"
QWEN3 = "@cf/qwen/qwen3-embedding-0.6b"
MODELS = (BGE_M3, QWEN3)

EMBEDDING_MODEL = BGE_M3
"""The one in use. ADR 0006 has the rule that chooses it, once, with `make eval-search`."""

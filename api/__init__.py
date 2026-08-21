"""HTTP seam over the deterministic pipeline + live extraction.

The API is the platform seam from the brief: a typed surface another team or agent can
call. It does NOT re-implement any decision — it wraps `reconciler` (deterministic) and
`extraction` (LLM at the edge) and serializes their existing types via
`extraction.serialize`. No route, priority, verdict, or amount is decided here.
"""

from .app import create_app

__all__ = ["create_app"]

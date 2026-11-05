"""SQLite persistence: ORM models and the `Store` repository.

`Base` (the declarative base) is intentionally not re-exported — it is an ORM internal;
import it from `parallax.db.models` if a migration/tooling path genuinely needs it.
"""

from parallax.db.models import RelationCache, RelationGroupResult, RunRecord
from parallax.db.store import Store

__all__ = ["Store", "RelationCache", "RelationGroupResult", "RunRecord"]

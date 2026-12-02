"""Imports every model so Base.metadata is complete (used by Alembic and tests)."""
from app.core.database import Base
from app.modules.administration import models as _administration  # noqa: F401
from app.modules.audit import models as _audit  # noqa: F401
from app.modules.auth import models as _auth  # noqa: F401
from app.modules.content import models as _content  # noqa: F401
from app.modules.daily_poems import models as _daily  # noqa: F401
from app.modules.literature import models as _literature  # noqa: F401
from app.modules.personal import models as _personal  # noqa: F401
from app.modules.review import models as _review  # noqa: F401
from app.modules.search import models as _search  # noqa: F401
from app.modules.sources import models as _sources  # noqa: F401
from app.modules.taxonomy import models as _taxonomy  # noqa: F401

metadata = Base.metadata

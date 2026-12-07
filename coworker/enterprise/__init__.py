"""Enterprise skill library integration.

The desktop app does not require a login: local skills and every local feature
keep working. This package adds an *optional* account and a centrally managed
skill library on top:

* ``EnterpriseSettings`` — the backend URL, stored per machine.
* ``EnterpriseAuth`` — login/refresh/logout, tokens held in the SecretStore.
* ``EnterpriseSkillSync`` — fetch the manifest, install skills, enforce the
  offline grace period, and purge on account disable.
* ``EnterpriseService`` — the small facade the sidecar and its HTTP routes use.
"""

from .auth import EnterpriseAuth
from .client import EnterpriseClient, EnterpriseError
from .service import EnterpriseService
from .settings import EnterpriseSettings, normalize_base_url
from .sync import EnterpriseSkillSync

__all__ = [
    "EnterpriseAuth",
    "EnterpriseClient",
    "EnterpriseError",
    "EnterpriseService",
    "EnterpriseSettings",
    "EnterpriseSkillSync",
    "normalize_base_url",
]

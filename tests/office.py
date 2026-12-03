"""LibreOffice for the Excel parity checks: one user profile per test process, so suites converting at the same time
(CI, parallel worktrees) never lock each other's profile."""
import os
import tempfile
from pathlib import Path


def soffice(*args):
    """The soffice command line with this process's own profile, then args."""
    profile = Path(tempfile.gettempdir()) / f"lo-profile-{os.getpid()}"
    return ["soffice", f"-env:UserInstallation={profile.as_uri()}", *args]

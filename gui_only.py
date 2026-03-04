"""
GUI-only dev entrypoint.

Starts the DearPyGui frontend without starting any pyrelay clients.
Important: sets cwd to backend/pyrelay-master so Plugins/MapViewerPlugin resource
loads (Resources/*.xml, *.json) that use relative paths work correctly.
"""

from __future__ import annotations

import os
import sys


def main() -> None:
    project_root = os.path.dirname(os.path.abspath(__file__))
    pyrelay_root = os.path.join(project_root, "backend", "pyrelay-master")

    # Make both roots importable regardless of cwd
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    if pyrelay_root not in sys.path:
        sys.path.insert(0, pyrelay_root)

    # Required so Plugins/MapViewerPlugin can open Resources/* via relative paths
    os.chdir(pyrelay_root)

    from frontend_gui.app import run

    run(pyrelay_root=pyrelay_root, resources_root=pyrelay_root)


if __name__ == "__main__":
    main()


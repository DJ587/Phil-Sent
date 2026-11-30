"""PyInstaller entry script. app.runtime first (thread pinning), then the application."""
import app.runtime  # noqa: F401

from app.main import main

raise SystemExit(main())

"""Vercel serverless Python entrypoint for Digital Rakshak Guardian."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from guardian_app.main import app  # noqa: E402, F401

import os

os.environ["APP_ENV"] = "test"

from .settings import *  # noqa: E402, F403

import json
import logging

from .context import _correlation_id


class JsonFormatter(logging.Formatter):
    """Journaux JSON avec correlation_id. Ne jamais y mettre de contenu de message ni de donnée personnelle."""

    def format(self, record):
        entry = {
            "time": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": _correlation_id.get(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)

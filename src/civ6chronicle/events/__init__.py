"""Event detection: turn parsed saves into a numbered, citable event log."""

from .detect import detect_events, detect_from_paths
from .model import Event, EventLog

__all__ = ["Event", "EventLog", "detect_events", "detect_from_paths"]

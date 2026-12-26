"""While a screen is put together nothing is changed, so what was read once need not be read again: see apps/core/reading.py."""
from apps.core.reading import is_reading, once, reading

__all__ = ["is_reading", "once", "reading"]

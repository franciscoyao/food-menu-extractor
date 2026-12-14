"""Unified multi-platform food delivery menu extractor.

Supported platforms:
  - Uber Eats  (ubereats.com)
  - Bolt Food  (food.bolt.eu / bolt.food)
  - Glovo      (glovoapp.com)
"""

from .router import detect_platform, fetch_menu, fetch_via_cdp, PLATFORMS

__all__ = ["detect_platform", "fetch_menu", "fetch_via_cdp", "PLATFORMS"]

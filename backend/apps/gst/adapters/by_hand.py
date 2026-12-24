"""
The way to the portal that needs no connection: the file is made here, a person uploads it on the portal, and enters here
what the portal answered. Nothing is ever sent from this module, so it has no sign-in and no calls; the steps are in
lifecycle.py, and they keep the same history of every attempt as the other ways.

It is also what a return falls back on when the chosen way is not connected on this installation.
"""
from __future__ import annotations

from ..models import GST_PORTAL
from . import Adapter


class ByHand(Adapter):
    code = "BY_HAND"
    portals = (GST_PORTAL,)
    by_hand = True

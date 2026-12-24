"""
A rate of GST has four parts: GST %, cess %, state cess %, and a cess per unit that no percentage can express.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal(0)
PAISA = Decimal("0.01")


def paise(value) -> Decimal:
    return Decimal(value).quantize(PAISA, ROUND_HALF_UP)


@dataclass(frozen=True)
class Rate:
    gst: Decimal = ZERO
    cess: Decimal = ZERO
    state_cess: Decimal = ZERO
    cess_per_unit: Decimal = ZERO  # rupees for each unit of quantity ("Cess Non-Advol")

    def on(self, taxable: Decimal, quantity: Decimal = ZERO, inter_state: bool = False) -> dict[str, Decimal]:
        """The tax on one line. Inside a state it is half central and half state tax, each rounded by itself."""
        whole = Decimal(taxable) * self.gst / 100
        half = paise(whole / 2)
        return {
            "igst": paise(whole) if inter_state else ZERO, "cgst": ZERO if inter_state else half, "sgst": ZERO if inter_state else half,
            "cess": paise(Decimal(taxable) * self.cess / 100 + Decimal(quantity) * self.cess_per_unit),
            "state_cess": paise(Decimal(taxable) * self.state_cess / 100),
        }

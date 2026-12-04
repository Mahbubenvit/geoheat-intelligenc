"""Per-pixel quality masks (True = usable pixel).

* Landsat C2 L2 ``QA_PIXEL`` (CFMASK) bit flags: 0 fill, 1 dilated cloud, 2 cirrus,
  3 cloud, 4 cloud shadow, 5 snow. Any of these set → unusable. Water (bit 7) is
  kept: it is a real surface temperature.
* Sentinel-2 L2A ``SCL`` classes: 0 no data, 1 saturated/defective, 3 cloud shadow,
  8/9 cloud medium/high probability, 10 thin cirrus, 11 snow → unusable.
* MODIS MOD11A1/MYD11A1 ``QC``: bits 0–1 = 00 (good) or 01 (produced, check other
  QA); bits 6–7 = LST error ≤ 1 K (00) or ≤ 2 K (01). Worse → unusable.
"""

from __future__ import annotations

import numpy as np

LANDSAT_BAD_BITS = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4) | (1 << 5)
S2_BAD_SCL = np.array([0, 1, 3, 8, 9, 10, 11], dtype=np.uint8)


def landsat_clear(qa: np.ndarray) -> np.ndarray:
    return (qa != 0) & ((qa.astype(np.uint32) & LANDSAT_BAD_BITS) == 0)


def s2_clear(scl: np.ndarray) -> np.ndarray:
    return ~np.isin(scl, S2_BAD_SCL)


def modis_good(qc: np.ndarray, max_error_class: int = 1) -> np.ndarray:
    qc = qc.astype(np.uint8)
    mandatory = qc & 0b11
    lst_error = (qc >> 6) & 0b11
    return (mandatory <= 1) & (lst_error <= max_error_class)

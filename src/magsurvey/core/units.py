"""Explicit magnetic-field unit handling.

The canonical internal unit for magnetic flux density is the **nanotesla (nT)**.
1 nT = 1 gamma (γ) exactly. Conversions are exact SI relationships:

* 1 T  = 1e9 nT
* 1 mT = 1e6 nT
* 1 µT = 1e3 nT
* 1 G (gauss, CGS) = 1e-4 T = 1e5 nT

No conversion is ever applied implicitly: the importer asks for the unit, and
:func:`to_nanotesla` raises for unknown units instead of guessing.
"""

from __future__ import annotations

import numpy as np

from magsurvey.core.errors import ParameterError

#: Multiplicative factor converting a value in the given unit to nanotesla.
FIELD_UNIT_TO_NT: dict[str, float] = {
    "nt": 1.0,
    "nanotesla": 1.0,
    "gamma": 1.0,
    "γ": 1.0,
    "ut": 1.0e3,
    "µt": 1.0e3,
    "μt": 1.0e3,  # Greek mu (U+03BC) as well as micro sign (U+00B5)
    "microtesla": 1.0e3,
    "mt": 1.0e6,
    "millitesla": 1.0e6,
    "t": 1.0e9,
    "tesla": 1.0e9,
    "g": 1.0e5,
    "gauss": 1.0e5,
}

#: Units accepted by the importer, for display in user interfaces.
SUPPORTED_FIELD_UNITS = ("nT", "gamma", "uT", "mT", "T", "G")


def normalise_unit_name(unit: str) -> str:
    """Return the lower-case lookup key for a unit string."""
    return unit.strip().replace(" ", "").lower()


def field_unit_factor(unit: str) -> float:
    """Factor that converts values in ``unit`` to nT.

    Raises
    ------
    ParameterError
        If the unit is not a recognised magnetic flux density unit.
    """
    key = normalise_unit_name(unit)
    if key not in FIELD_UNIT_TO_NT:
        raise ParameterError(
            f"Unknown magnetic field unit {unit!r}. Supported units: "
            f"{', '.join(SUPPORTED_FIELD_UNITS)}. The toolkit never guesses units."
        )
    return FIELD_UNIT_TO_NT[key]


def to_nanotesla(values, unit: str) -> np.ndarray:
    """Convert an array of magnetic field values to nT."""
    return np.asarray(values, dtype=float) * field_unit_factor(unit)


#: Magnetic constant mu_0 in T·m/A. Since the 2019 SI redefinition mu_0 is a
#: measured quantity; this CODATA value differs from 4πe-7 by ~5e-10 (relative),
#: which is negligible for geophysical modelling.
MU_0 = 1.25663706212e-6

#: mu_0 / (4 pi) in T·m/A, used in dipole and prism forward models.
CM = MU_0 / (4.0 * np.pi)

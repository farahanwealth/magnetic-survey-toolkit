"""Exception and warning types.

The distinction matters scientifically:

* :class:`MetadataError` — an operation cannot proceed because essential
  metadata (CRS, date, time zone, field parameters ...) is missing. The software
  must *ask*, never guess.
* :class:`PreconditionError` — the dataset is in the wrong state for the
  operation (e.g. subtracting IGRF from data already reduced to an anomaly).
* :class:`ScientificWarning` — the operation ran, but the result has a
  limitation the user must know about (instability, extrapolation, edge effects).
"""

from __future__ import annotations


class MagSurveyError(Exception):
    """Base class for all toolkit errors."""


class MetadataError(MagSurveyError):
    """Essential metadata is missing or inconsistent."""


class PreconditionError(MagSurveyError):
    """The input dataset is not in a valid state for the requested operation."""


class ImportFormatError(MagSurveyError):
    """A file could not be parsed in the requested format."""


class ParameterError(MagSurveyError):
    """An operation parameter is missing, of the wrong type or out of range."""


class Cancelled(MagSurveyError):
    """The user stopped a running operation; it leaves no result."""

    def __init__(self, message: str = "Stopped. Nothing was changed."):
        super().__init__(message)


class ScientificWarning(UserWarning):
    """A result is valid but has a scientific limitation the user must see."""

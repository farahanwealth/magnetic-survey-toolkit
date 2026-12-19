"""Magnetic Survey Processing Toolkit (``magsurvey``).

A modular engine for importing, quality-controlling, correcting, gridding,
transforming and interpreting magnetic survey data, with full provenance.

The scientific engine has no GUI dependency. Typical use::

    import magsurvey as ms
    ds = ms.io.read_table("survey.csv", roles={"x": "E", "y": "N", "field": "TMI"},
                          crs="EPSG:32631", field_kind="anomaly")

See ``docs/`` for theory notes and conventions.
"""

from magsurvey._version import __version__
from magsurvey.core.dataset import (
    ColumnRoles,
    DatasetMeta,
    FieldKind,
    GridDataset,
    Provenance,
    SurveyDataset,
    VolumeDataset,
)

__all__ = [
    "__version__",
    "ColumnRoles",
    "DatasetMeta",
    "FieldKind",
    "GridDataset",
    "Provenance",
    "SurveyDataset",
    "VolumeDataset",
]

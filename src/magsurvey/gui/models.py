"""Qt item models."""

from __future__ import annotations

import numpy as np
import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor


class PandasModel(QAbstractTableModel):
    """Read-only, virtualised view of a DataFrame (handles millions of rows:
    only visible cells are formatted). Rows with ``qc_any`` set are tinted and
    numbers are right-aligned."""

    def __init__(self, df: pd.DataFrame | None = None):
        super().__init__()
        self._df = pd.DataFrame() if df is None else df
        self._flags = self._df["qc_any"].fillna(False).to_numpy(bool) if "qc_any" in self._df.columns else None
        self._cols = list(self._df.columns)
        self._numeric = [pd.api.types.is_numeric_dtype(self._df[c]) for c in self._cols]

    def set_frame(self, df: pd.DataFrame) -> None:
        self.beginResetModel()
        self._df = df
        self._flags = df["qc_any"].fillna(False).to_numpy(bool) if "qc_any" in df.columns else None
        self._cols = list(df.columns)
        self._numeric = [pd.api.types.is_numeric_dtype(df[c]) for c in self._cols]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self._cols)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.DisplayRole:
            v = self._df.iat[index.row(), index.column()]
            if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT:
                return ""
            if isinstance(v, (float, np.floating)):
                return f"{v:.6g}" if abs(v) < 1e7 else f"{v:.2f}"
            return str(v)
        if role == Qt.TextAlignmentRole and index.column() < len(self._numeric) and self._numeric[index.column()]:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.BackgroundRole and self._flags is not None and self._flags[index.row()]:
            from magsurvey.gui.theme import current

            return QColor(current().danger_soft)
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return self._cols[section] if section < len(self._cols) else None
        return str(section + 1)

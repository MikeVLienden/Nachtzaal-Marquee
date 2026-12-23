"""Virtualized result set: only decorate rows requested by Qt, not every poster in the catalogue."""

from collections import OrderedDict
from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt, Property, Signal, Slot


class CatalogueRows(QAbstractListModel):
    lengthChanged = Signal()
    Role = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(self, decorate, parent=None):
        super().__init__(parent)
        self._rows = []
        self._recent = OrderedDict()
        self._decorate = decorate

    def replace(self, rows):
        self.beginResetModel()
        self._rows = rows
        self._recent.clear()
        self.endResetModel()
        self.lengthChanged.emit()

    @Property(int, notify=lengthChanged)
    def length(self):
        return len(self._rows)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self):
        return {self.Role: b'modelData'}

    def data(self, index, role):
        return self.get(index.row()) if role == self.Role and index.isValid() else None

    @Slot(str, result=int)
    def indexOfId(self, ident):
        # Selection restoration must not decorate the complete catalogue.
        for index, row in enumerate(self._rows):
            if row.get('id') == ident or ident in (row.get('copies') or []):
                return index
        return -1

    @Slot(int, result='QVariantMap')
    def get(self, index):
        if not 0 <= index < len(self._rows):
            return {}
        if index in self._recent:
            self._recent.move_to_end(index)
            return self._recent[index]
        rows = self._decorate([self._rows[index]])
        row = rows[0] if rows else {}
        self._recent[index] = row
        if len(self._recent) > 96:
            self._recent.popitem(last=False)
        return row

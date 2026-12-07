"""Qt virtual tables: no QWidget per cell and no mutations of analysis data."""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QColor
from src.ui.qt_theme import FAIL,WARN,PASS,TEXT


class RecordModel(QAbstractTableModel):
    def __init__(self, columns, rows=(), parent=None):
        super().__init__(parent)
        self.columns=list(columns)
        self.rows=list(rows)

    def replace(self, rows):
        self.beginResetModel()
        self.rows=list(rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0<=index.row()<len(self.rows) or not 0<=index.column()<len(self.columns):
            return None
        row=self.rows[index.row()]
        key=self.columns[index.column()][0]
        value=row.get(key)
        if role==Qt.ItemDataRole.UserRole:
            return value if type(value) in (int,float,str) else str(value) if value is not None else None
        if role in (Qt.ItemDataRole.DisplayRole,Qt.ItemDataRole.ToolTipRole):
            if value is None:
                return "未获取"
            if isinstance(value,float):
                return f"{value:.6g}"
            if isinstance(value,(list,tuple)):
                return " / ".join(map(str,value))
            if key=="status":
                return {"info":"信息 / 未判定","warn_limit":"候选 / 临界需复核","review":"需复核",
                        "pass":"满足当前范围","fail":"不符合","measured":"已量测","missing":"缺资料",
                        "partial":"部分范围","incomplete":"未完成","matched":"位号/已提供字段无冲突",
                        "not_applicable":"不适用","conflict":"明确冲突","dnp":"明确DNP一致"}.get(value,str(value))
            return str(value)
        if role==Qt.ItemDataRole.ForegroundRole and key in ("status","verdict","phase"):
            return QColor({"fail":FAIL,"warn_limit":WARN,"review":WARN,"pass":PASS}.get(value,TEXT))
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.DisplayRole:
            return self.columns[section][1] if orientation==Qt.Orientation.Horizontal else str(section+1)
        return None

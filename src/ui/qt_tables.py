"""Consistent virtual tables with numeric sort, status filters and row details."""
from PySide6.QtCore import Qt, QSortFilterProxyModel
from PySide6.QtWidgets import (QTableView,QHeaderView,QAbstractItemView,QWidget,QVBoxLayout,
                               QHBoxLayout,QLineEdit,QComboBox,QLabel,QPlainTextEdit,QSplitter)
from src.ui.qt_models import RecordModel


class RecordProxy(QSortFilterProxyModel):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.status_filter="all"
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterKeyColumn(-1)
        self.setSortRole(Qt.ItemDataRole.UserRole)

    def lessThan(self,left,right):
        a=self.sourceModel().data(left,Qt.ItemDataRole.UserRole)
        b=self.sourceModel().data(right,Qt.ItemDataRole.UserRole)
        if a is None or b is None:
            return a is not None and b is None
        if type(a) in (int,float) and type(b) in (int,float):
            return a<b
        if (type(a) in (int,float))!=(type(b) in (int,float)):
            return type(a) in (int,float)
        return str(a).casefold()<str(b).casefold()

    def filterAcceptsRow(self,row,parent):
        if not super().filterAcceptsRow(row,parent):
            return False
        record=self.sourceModel().rows[row]
        status=record.get("status","")
        if self.status_filter=="problems":
            return status in ("fail","warn_limit","review","conflict")
        if self.status_filter=="missing":
            return status in ("missing","unavailable","incomplete","info","partial")
        return self.status_filter=="all" or status==self.status_filter

    def set_status(self,value):
        if hasattr(self,"beginFilterChange"):
            self.beginFilterChange()
        self.status_filter=value
        if hasattr(self,"endFilterChange"):
            self.endFilterChange()
        else:
            self.invalidateFilter()


def table(columns,rows=()):
    view=QTableView()
    model=RecordModel(columns,rows,view)
    proxy=RecordProxy(view);proxy.setSourceModel(model)
    view.setModel(proxy)
    view.setAlternatingRowColors(True)
    view.setSortingEnabled(True)
    view.sortByColumn(-1,Qt.SortOrder.AscendingOrder)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setWordWrap(False)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    view.horizontalHeader().setStretchLastSection(True)
    view.horizontalHeader().setMinimumSectionSize(65)
    view.verticalHeader().setDefaultSectionSize(30)
    widths={"category":100,"item":240,"label":220,"name":200,"layer":130,"source":220,
            "scope":320,"message":480,"note":480,"reason":480,"required_data":420,"status":145}
    for i,(key,_) in enumerate(columns):view.setColumnWidth(i,widths.get(key,105))
    return view,model,proxy


class TablePanel(QWidget):
    def __init__(self,view,model,proxy,parent=None):
        super().__init__(parent)
        self.model,self.proxy=model,proxy
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0)
        tools=QHBoxLayout();layout.addLayout(tools)
        self.search=QLineEdit();self.search.setPlaceholderText("输入关键字筛选全部列；完整内容见下方详情")
        tools.addWidget(self.search,1)
        self.status=QComboBox()
        for label,key in (("全部状态","all"),("不符合 / 待复核","problems"),("缺资料 / 部分检查","missing"),("满足当前范围","pass")):
            self.status.addItem(label,key)
        tools.addWidget(self.status)
        self.count=QLabel();tools.addWidget(self.count)
        split=QSplitter(Qt.Orientation.Vertical);layout.addWidget(split,1)
        self.split=split
        split.setChildrenCollapsible(False);split.setCollapsible(0,False)
        view.setMinimumHeight(150)
        split.addWidget(view)
        self.details=QPlainTextEdit();self.details.setReadOnly(True);self.details.setMaximumHeight(80);self.details.setMinimumHeight(34)
        self.details.setPlaceholderText("选中一行查看完整字段、来源和范围；双击有坐标项可定位")
        split.addWidget(self.details);split.setStretchFactor(0,1);split.setStretchFactor(1,0);split.setSizes([520,65])
        self.search.textChanged.connect(proxy.setFilterFixedString)
        self.search.textChanged.connect(self.refresh)
        self.status.currentIndexChanged.connect(lambda:self.proxy.set_status(self.status.currentData()))
        self.status.currentIndexChanged.connect(self.refresh)
        view.selectionModel().currentRowChanged.connect(self._selected)
        for signal in (model.modelReset,proxy.rowsInserted,proxy.rowsRemoved,proxy.modelReset,proxy.layoutChanged):
            signal.connect(self.refresh)
        self.refresh()

    def refresh(self,*_args):
        self.count.setText(f"{self.proxy.rowCount()} / {self.model.rowCount()} 行")
        self.details.clear()

    def _selected(self,index,_previous):
        if not index.isValid():
            self.details.clear();return
        row=self.model.rows[self.proxy.mapToSource(index).row()]
        labels=dict(self.model.columns)
        self.details.setPlainText("\n".join(f"{labels.get(k,k)}：{v if v is not None else '未获取'}" for k,v in row.items()
                                            if k!="geometry_wkb"))

"""Five-section Qt Widgets workbench. No Tk imports or nested Tk event loops."""
from copy import deepcopy
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,
    QStackedWidget,QFileDialog,QMessageBox,QTabWidget,QLineEdit,QSplitter,
    QDialog,QDialogButtonBox,QFormLayout,QPlainTextEdit,QInputDialog,QProgressBar,QToolButton,QGridLayout,
    QListWidget,QListWidgetItem,QAbstractItemView,QMenu)

from src.ui.qt_tables import table,TablePanel
from src.ui.qt_tasks import QtTasks
from src.ui.qt_viewer import BoardWidget
from src.ui.qt_state import WorkbenchState
from src.ui.qt_controller import WorkbenchController,brd_replacement_candidate
from src.application.qt_workbench import import_source,analyze_source,smt_profiles,network_view_model
from src.application.pcb_inputs import DFM_FIELDS,import_stackup
from src.application.version import BUILD_ID


from src.ui.qt_theme import QSS as STYLE


class CheckListWidget(QListWidget):
    """Checkable option list: all/none buttons plus range toggling.

    Clicking a row toggles it.  Shift+click (or Shift+right-click) applies the
    new state to every row between the previous click and this one; a plain
    right-click toggles just that row.  This mirrors the layer list's
    click-to-toggle behaviour and lets reviewers turn off/on a block of report
    sections without nine individual clicks.
    """

    checkedChanged=Signal()

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setUniformItemSizes(True)
        self._anchor=None
        self.itemChanged.connect(lambda *_:self.checkedChanged.emit())

    def add_option(self,text,checked=False):
        item=QListWidgetItem(text)
        item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.addItem(item)
        return item

    def is_checked(self,index):
        item=self.item(index)
        return bool(item and item.checkState()==Qt.CheckState.Checked)

    def checked_states(self):
        return [self.is_checked(row) for row in range(self.count())]

    def set_all(self,checked):
        self.blockSignals(True)
        for row in range(self.count()):
            self.item(row).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.blockSignals(False)
        self._anchor=None
        self.checkedChanged.emit()

    def invert(self):
        self.blockSignals(True)
        for row in range(self.count()):
            item=self.item(row)
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked
                               else Qt.CheckState.Checked)
        self.blockSignals(False)
        self._anchor=None
        self.checkedChanged.emit()

    def contextMenuEvent(self,event):
        menu=QMenu(self)
        menu.addAction("全选",lambda:self.set_all(True))
        menu.addAction("全不选",lambda:self.set_all(False))
        menu.addAction("反选",self.invert)
        menu.exec(event.globalPos())
        event.accept()

    def toggle_range(self,index,checked):
        start=self._anchor if self._anchor is not None else index
        low,high=sorted((start,index))
        self.blockSignals(True)
        for row in range(low,high+1):
            self.item(row).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.blockSignals(False)
        self._anchor=index
        self.checkedChanged.emit()

    def mousePressEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if item is not None and event.button() in (Qt.MouseButton.LeftButton,Qt.MouseButton.RightButton):
            index=self.row(item)
            checked=item.checkState()!=Qt.CheckState.Checked
            if event.modifiers()&Qt.KeyboardModifier.ShiftModifier:
                self.toggle_range(index,checked)
            else:
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self._anchor=index
            self.setCurrentItem(item)
            event.accept()
            return
        super().mousePressEvent(event)


class NetworkDialog(QDialog):
    def __init__(self,inventory,parent=None):
        super().__init__(parent)
        self.setWindowTitle("网络定位 · Qt")
        self.resize(1180,760)
        self.inventory=inventory
        context=getattr(parent,"context",None)
        limits=dict(max_workers=context.config.max_workers,max_pending=context.config.max_pending) if context else {}
        self.tasks=QtTasks(self,context.deployment["license"]["expires"] if context else None,**limits)
        self.selection_revision=0
        self.close_waiting=False
        self._next_view=None
        self.tasks.changed.connect(self._start_latest_view)
        layout=QVBoxLayout(self)
        self.source=QComboBox()
        self.sources=inventory.get("alternatives") or [inventory]
        for source in self.sources:
            self.source.addItem(source.get("name_source","未知来源"))
        layout.addWidget(self.source)
        split=QSplitter();layout.addWidget(split,1)
        side=QWidget();left=QVBoxLayout(side)
        self.search=QLineEdit();self.search.setPlaceholderText("网络名 / 分类筛选")
        left.addWidget(self.search)
        self.tree,self.model,self.proxy=table([("name","网络名"),("pins","引脚"),("vias","过孔"),("traces","走线"),("trace_length_mm","长度mm")])
        self.tree.horizontalHeader().setMinimumSectionSize(42)
        for i,width in enumerate((138,46,64,46,90)):self.tree.setColumnWidth(i,width)
        left.addWidget(self.tree);split.addWidget(side)
        tabs=QTabWidget();split.addWidget(tabs);split.setStretchFactor(1,1)
        self.board=BoardWidget();tabs.addTab(self.board,"图形预览")
        self.items,self.item_model,_=table([("kind","类型"),("layer","层"),("x_mm","X mm"),("y_mm","Y mm"),
            ("w_mm","宽mm"),("h_mm","高mm"),("refdes","位号"),("pin","引脚")])
        tabs.addTab(self.items,"逐项坐标")
        self.details=QPlainTextEdit();self.details.setReadOnly(True);tabs.addTab(self.details,"网络详情")
        split.setSizes([405,775])
        self.net_summary=QLabel();self.net_summary.setWordWrap(True);layout.addWidget(self.net_summary)
        self.source.currentIndexChanged.connect(self._source)
        self.search.textChanged.connect(self.proxy.setFilterFixedString)
        self.search.textChanged.connect(self._filtered)
        self.tree.selectionModel().currentRowChanged.connect(self._select)
        self._source(0)

    def _source(self,index):
        if not 0<=index<len(self.sources):return
        self.selection_revision+=1
        self._next_view=None
        self.tasks.cancel()
        self.inventory=self.sources[index]
        self.model.replace([dict(row,trace_length_mm=row.get("trace_length_mm") if row.get("traces") else None,
                                 vias=None if row.get("via_count_known") is False else row.get("vias"),
                                 traces=None if not row.get("traces") and row.get("unclassified_copper_shapes") else row.get("traces"))
                            for row in self.inventory.get("nets",[])])
        self.board.set_model(dict(layers=[],issues=[],bounds=None))
        self.item_model.replace([])
        self.details.clear()
        self.net_summary.setText(f"当前来源 {len(self.inventory.get('nets',[]))} 个网络；不混合其他来源坐标")
        if self.proxy.rowCount():
            self.tree.selectRow(0)

    def _select(self,current,_previous):
        if not current.isValid():
            self._filtered()
            return
        row=self.model.rows[self.proxy.mapToSource(current).row()]
        self.selection_revision+=1
        revision=self.selection_revision
        inv=self.inventory;name=row["name"]
        self.tasks.cancel()
        self.board.set_model(dict(layers=[],issues=[],bounds=None,notes=["正在构建当前网络视图，旧网络不冒充当前选择"]))
        self._next_view=(revision,inv,name)
        self._start_latest_view()
        self.item_model.replace(row.get("items",[]))
        self.details.setPlainText("\n".join(f"{key}: {row.get(key,'未获取')}" for key in
            ("name","class","layers","bbox","center","width_min_mm","width_max_mm","pins","vias","traces"))
            +"\n\n"+row.get("trace_scope","")+"\n"+"\n".join(self.inventory.get("warnings",[])))
        bbox=row.get('bbox') or {};center=row.get('center') or {}
        size=f"{bbox['w_mm']:.4g} × {bbox['h_mm']:.4g} mm" if bbox else "未获取"
        location=f"({center['x']:.4g}, {center['y']:.4g}) mm" if center else "未获取"
        self.net_summary.setText(f"{name}  ·  外框 {size}  ·  中心 {location}")

    def _start_latest_view(self):
        if self.tasks.pending or self.close_waiting or self._next_view is None:return
        revision,inv,name=self._next_view;self._next_view=None
        def done(model):
            if revision==self.selection_revision:self.board.set_model(model)
        def failed(error):
            if revision==self.selection_revision:self.net_summary.setText("网络视图未取得："+str(error))
        self.tasks.submit("network-view",lambda progress:network_view_model(inv,name),done,failed)

    def _filtered(self,*_args):
        if self.proxy.rowCount()==0:
            self._next_view=None
            self.selection_revision+=1;self.tasks.cancel()
            self.board.set_model(dict(layers=[],issues=[],bounds=None,notes=["筛选结果为空"]))
            self.item_model.replace([]);self.details.clear()
            self.net_summary.setText("没有匹配网络；已清除旧网络预览")
        elif not self.tree.currentIndex().isValid():
            self.tree.selectRow(0)

    def reject(self):
        self.close()  # Esc must honor worker cancellation before dialog deletion.

    def closeEvent(self,event):
        self._next_view=None
        self.selection_revision+=1
        self.tasks.cancel()
        self.hide()
        if self.tasks.pending:
            if not self.close_waiting:
                self.tasks.changed.connect(self._close_when_idle)
                self.close_waiting=True
            event.ignore()
        else:event.accept()

    def _close_when_idle(self):
        if not self.tasks.pending:self.close()


class QtWorkbench(QMainWindow):
    # Legacy attribute names stay available as delegating properties so every
    # caller and test keeps working; the controller is the only state writer.
    @property
    def imported(self):return self.state.primary
    @imported.setter
    def imported(self,value):self.state.primary=value
    @property
    def supplements(self):return self.state.supplements
    @supplements.setter
    def supplements(self,value):self.state.supplements=list(value or [])
    @property
    def bom(self):return self.state.bom
    @bom.setter
    def bom(self,value):self.state.bom=value
    @property
    def stackup(self):return self.state.stackup
    @stackup.setter
    def stackup(self,value):self.state.stackup=value
    @property
    def options(self):return self.state.options
    @options.setter
    def options(self,value):self.state.options=value or {}
    @property
    def brd_settings(self):return self.state.brd_settings
    @brd_settings.setter
    def brd_settings(self,value):self.state.brd_settings=value or dict(editor_path="",odb_exporter="")
    @property
    def result(self):return self.state.result
    @result.setter
    def result(self,value):self.state.result=value
    @property
    def smt_result(self):return self.state.smt_result
    @smt_result.setter
    def smt_result(self,value):self.state.smt_result=value
    @property
    def smt_design(self):return self.state.smt_design
    @smt_design.setter
    def smt_design(self,value):self.state.smt_design=value or {}
    @property
    def model(self):return self.state.model
    @model.setter
    def model(self,value):self.state.model=value
    @property
    def view_models(self):return self.state.view_models
    @view_models.setter
    def view_models(self,value):self.state.view_models=list(value or [])
    @property
    def batch_mode(self):return self.state.batch_mode
    @batch_mode.setter
    def batch_mode(self,value):self.state.batch_mode=bool(value)
    @property
    def revision(self):return self.state.revision
    @revision.setter
    def revision(self,value):self.state.revision=value
    @property
    def source_generation(self):return self.state.import_generation
    @source_generation.setter
    def source_generation(self,value):self.state.import_generation=value

    def __init__(self,context=None,parent=None):
        from src.ui.qt_fonts import ensure_ui_font
        ensure_ui_font()
        super().__init__(parent)
        self.context=context
        self.state=WorkbenchState()
        self.controller=WorkbenchController(self.state)
        self.analysis_revision=None
        self.license_valid=True
        self.network_windows=[]
        self.close_requested=False
        self.setWindowTitle("MPA · PCB/SMT工作台")
        display_menu=self.menuBar().addMenu("显示")
        about_menu=display_menu.addMenu("关于")
        self.notices_action=about_menu.addAction("第三方许可…")
        self.notices_action.setStatusTip("查看随程序分发的第三方组件版本与许可全文")
        self.notices_action.triggered.connect(self.show_notices)
        inputs_menu=self.menuBar().addMenu("资料")
        inputs_menu.addAction("新建资料集（清空当前导入）",self.new_source_set)
        inputs_menu.addAction("导出联合分析身份/配准合同模板…",self.save_joint_contract)
        inputs_menu.addAction("导入联合分析身份/配准合同…",self.browse_joint_contract)
        inputs_menu.addAction("导出PCBA问题检查模板（含装配8项）…",self.save_pcba_reference)
        self.resize(1360,880)
        self.setMinimumSize(960,640)
        screen=self.screen()
        if screen is not None:
            area=screen.availableGeometry()
            self.resize(min(1360,max(800,area.width()-40)),min(880,max(600,area.height()-60)))
            self.setMinimumSize(min(960,max(800,area.width()-40)),min(640,max(600,area.height()-60)))
        self.setStyleSheet(STYLE)
        import sys
        resource=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[2]))
        self.setWindowIcon(QIcon(str(resource/"eq.ico")))
        expires=context.deployment["license"]["expires"] if context else None
        limits=dict(max_workers=context.config.max_workers,max_pending=context.config.max_pending) if context else {}
        self.tasks=QtTasks(self,expires,**limits)
        self.tasks.changed.connect(self._availability)
        self.tasks.progress.connect(self._progress)
        host=QWidget();self.setCentralWidget(host);outer=QVBoxLayout(host)
        header=QHBoxLayout();outer.addLayout(header)
        title=QLabel("MPA PCB 制作分析");self.title_label=title
        title.setStyleSheet("font-size:20px;font-weight:600;")
        header.addWidget(title);header.addStretch()
        self.scope=QComboBox();self.scope.addItems(["仅 PCB","PCB + SMT","仅 SMT"]);header.addWidget(self.scope)
        self.scope.setToolTip("可执行PCB、SMT或联合分析；SMT使用当前来源实际对象/明确规则，缺资料不作通过。BRD实体证据不可套到独立ODB/Gerber。")
        self.run_button=QPushButton("执行分析");self.run_button.setProperty("primary",True)
        self.run_button.clicked.connect(self.run_analysis);header.addWidget(self.run_button)
        self.cancel_button=QPushButton("取消任务");self.cancel_button.clicked.connect(self.tasks.cancel);header.addWidget(self.cancel_button)
        self.pages=QStackedWidget()
        nav=QHBoxLayout();outer.addLayout(nav)
        self.nav_buttons=[]
        for i,name in enumerate(("数据源","检查","问题","版图","报告")):
            button=QPushButton(name);button.setCheckable(True);button.setProperty("section",True)
            button.clicked.connect(lambda checked=False,index=i:self.pages.setCurrentIndex(index));nav.addWidget(button)
            self.nav_buttons.append(button)
        self.pages.currentChanged.connect(self._navigation)
        outer.addWidget(self.pages,1)
        self._sources_page();self._checks_page();self._issues_page();self._board_page();self._reports_page()
        self._navigation(0)
        self.task_progress=QProgressBar();self.task_progress.setRange(0,0);self.task_progress.setMaximumWidth(180)
        self.task_progress.hide();self.statusBar().addPermanentWidget(self.task_progress)
        self.license_timer=QTimer(self)
        self.license_timer.setInterval(1000)
        self.license_timer.timeout.connect(self._check_license)
        self.license_timer.start()
        self.scope.currentIndexChanged.connect(self._availability)
        self._availability()
        self.statusBar().showMessage("先导入 BRD / ODB++ / Gerber / IPC-2581 和可选 BOM，再执行；导入不启动完整分析")

    def _page(self):
        page=QWidget();self.pages.addWidget(page)
        return QVBoxLayout(page)

    def _navigation(self,index):
        for i,button in enumerate(self.nav_buttons):button.setChecked(i==index)

    def _progress(self,key,text):
        self.statusBar().showMessage(text)
        if key=="analysis" and hasattr(self,"execution_log"):
            if self.analysis_revision!=self.revision:return
            self.execution_log.appendPlainText(text)
            labels={"snapshot":"核验当前BRD/BOM快照","extracta":"提取原生器件、叠构和对象","ipc_export":"导出IPC网表与制造交换资料", "gerber":"导出Gerber",
                "drill":"导出钻孔资料","route":"导出槽/铣资料","odb":"导出ODB++（需独立转换器）","gerber_analysis":"检查本轮Gerber制造几何",
                "odb_analysis":"检查本轮ODB++对象","export_consistency":"核对原生导出一致性","design_checks":"比较设计与板厂能力","verdict":"汇总结论和覆盖缺口"}
            self.analysis_indicator.set_state("running",labels.get(text,text))

    def _sources_page(self):
        layout=self._page()
        actions=QHBoxLayout();layout.addLayout(actions)
        self.import_button=QPushButton("导入文件…");self.import_button.clicked.connect(self.browse_source);actions.addWidget(self.import_button)
        self.import_button.setToolTip("可混选BRD、Gerber、ODB++、BOM、坐标和IPC；识别并确认后一起分析，重复导入追加而不覆盖")
        self.folder_button=QPushButton("导入目录…");self.folder_button.clicked.connect(lambda:self.browse_source(True));actions.addWidget(self.folder_button)
        self.bom_button=QPushButton("导入 BOM…");self.bom_button.clicked.connect(self.browse_bom);actions.addWidget(self.bom_button)
        self.stack_button=QPushButton("导入确认叠构…");self.stack_button.clicked.connect(self.browse_stackup);actions.addWidget(self.stack_button)
        self.geometry_button=QPushButton("工艺 / 对象配置…");self.geometry_button.clicked.connect(self.browse_options);actions.addWidget(self.geometry_button)
        self.source_label=QLabel("尚未导入；IPC-2581 B/C 支持子集，未知元素保留缺口")
        self.source_label.setWordWrap(True);layout.addWidget(self.source_label)
        self.source_label.setToolTip("主来源可仅BRD、仅ODB++或Gerber；补充IPC/坐标和BOM均可选。先导入，再执行PCB分析。")
        supplements_bar=QHBoxLayout()
        self.supplement_button=QPushButton("补充制造 / IPC / 坐标…");self.supplement_button.clicked.connect(self.browse_supplement);supplements_bar.addWidget(self.supplement_button)
        self.clear_supplement_button=QPushButton("清除补充资料");self.clear_supplement_button.clicked.connect(self.clear_supplements);supplements_bar.addWidget(self.clear_supplement_button)
        self.supplement_label=QLabel("PCB / SMT · 可选IPC/坐标/BOM · 缺资料需复核")
        self.supplement_label.setToolTip("①BRD提取并导出后检查；②ODB++/Gerber直接检查。SMT对象按当前来源，补充资料独立坐标，不混图。")
        self.supplement_label.setMinimumWidth(0);supplements_bar.addWidget(self.supplement_label,1)
        self.supplement_label.hide()
        settings_bar=QHBoxLayout();layout.addLayout(settings_bar)
        options_toggle=QToolButton();self.options_toggle=options_toggle;options_toggle.setText("分析条件")
        options_toggle.setCheckable(True);options_toggle.setChecked(False);options_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        options_toggle.setArrowType(Qt.ArrowType.RightArrow);settings_bar.addWidget(options_toggle)
        self.brd_settings_button=QPushButton("BRD 分析设置…")
        self.brd_settings_button.setToolTip("仅用于BRD原生数据提取和同源制造资料导出；留空自动发现，不影响内置版图显示")
        self.brd_settings_button.clicked.connect(self.configure_brd)
        settings_bar.addWidget(self.brd_settings_button);settings_bar.addLayout(supplements_bar);settings_bar.addStretch()
        route_note=QLabel("PCB / SMT按当前来源检查 · 缺数据不等于通过")
        route_note.setToolTip("先导入BRD或ODB++/Gerber主来源；补充网表/坐标/BOM均可选。版本和坐标系不自动猜测。")
        settings_bar.addWidget(route_note)
        settings_body=QWidget();self.settings_body=settings_body;form=QGridLayout(settings_body);layout.addWidget(settings_body)
        form.setContentsMargins(0,2,0,2);form.setHorizontalSpacing(12);form.setVerticalSpacing(5)
        form.setColumnStretch(1,1);form.setColumnStretch(3,1)
        options_toggle.toggled.connect(settings_body.setVisible)
        settings_body.hide()
        options_toggle.toggled.connect(lambda shown:options_toggle.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow))
        self.factory=QComboBox();self.factory.addItem("红版","hongban");self.factory.addItem("四会","sihui")
        self.board_type=QComboBox();self.board_type.addItem("Rigid 硬板","rigid");self.board_type.addItem("Flex / Rigid-Flex","flex")
        self.level=QComboBox()
        self.output=QLineEdit(str(Path.home()/"Documents/MPA-PCB-SMT"))
        self.smt_supplier=QComboBox();self.smt_supplier.addItem("立景 / Lijing","lijing");self.smt_supplier.addItem("同兴达 / TXD","txd");self.smt_supplier.addItem("共进 / Gongjing","gongjing")
        self.smt_profile=QComboBox()
        for row,(left,first,right,second) in enumerate((("PCB 板厂",self.factory,"板类型",self.board_type),
                ("能力等级",self.level,"SMT 供应商",self.smt_supplier))):
            form.addWidget(QLabel(left),row,0);form.addWidget(first,row,1)
            form.addWidget(QLabel(right),row,2);form.addWidget(second,row,3)
        form.addWidget(QLabel("SMT 产线"),2,0);form.addWidget(self.smt_profile,2,1,1,3)
        output_row=QWidget();bar=QHBoxLayout(output_row);bar.setContentsMargins(0,0,0,0);bar.addWidget(self.output,1)
        self.output_button=QPushButton("选择文件夹…");self.output_button.clicked.connect(self.browse_output);bar.addWidget(self.output_button)
        form.addWidget(QLabel("分析输出目录"),3,0);form.addWidget(output_row,3,1,1,3)
        self.smt_supplier.currentIndexChanged.connect(self._load_smt)
        self.factory.currentIndexChanged.connect(self._levels)
        self.board_type.currentIndexChanged.connect(self._levels)
        for combo in (self.factory,self.board_type,self.level,self.smt_supplier,self.smt_profile):
            combo.currentIndexChanged.connect(self.invalidate)
        self._levels();self._load_smt()
        self.settings_summary=QLabel();layout.insertWidget(3,self.settings_summary)
        for combo in (self.factory,self.board_type,self.level):combo.currentTextChanged.connect(self._settings_summary)
        self._settings_summary()
        tabs=QTabWidget();layout.addWidget(tabs,1)
        self.parameter_table,self.parameter_model,_=table([("label","自动获取参数"),("value","数值"),("unit","单位"),("source","来源"),("reason","范围 / 未获取原因")])
        tabs.addTab(TablePanel(self.parameter_table,self.parameter_model,self.parameter_table.model()),"自动获取参数")
        self.stack_table,self.stack_model,_=table([("index","层号"),("name","铜层"),("copper_um","铜厚um"),("source","依据")]);tabs.addTab(self.stack_table,"逐层叠构")
        from src.ui.qt_stackup import StackupView
        self.stack_view=StackupView();tabs.addTab(self.stack_view,"叠构剖面")
        self.material_table,self.material_model,_=table([("kind","材料类型"),("label","名称"),("thickness_um","厚度um"),("source","来源")]);tabs.addTab(self.material_table,"非铜材料")
        self.bom_table,self.bom_model,_=table([("refdes","位号"),("part_number","料号"),("footprint","封装"),("side","面别"),("dnp","DNP")]);tabs.addTab(self.bom_table,"BOM")
        self.input_table,self.input_model,_=table([("kind","资料类型"),("role","角色"),("path","原始文件/集合"),("step","Step"),("status","状态")])
        tabs.addTab(self.input_table,"已导入资料集")
        self._parameters(None)

    def _checks_page(self):
        layout=self._page()
        from src.ui.qt_progress import AnalysisIndicator
        self.analysis_indicator=AnalysisIndicator();layout.addWidget(self.analysis_indicator)
        metrics=QHBoxLayout();layout.addLayout(metrics)
        self.metric_labels={}
        for key,title in (("verdict","结论"),("fail","不符合"),("review","候选 / 待复核"),("layers","逐层量测")):
            label=QLabel(title+"：未执行");label.setProperty("metric",True);metrics.addWidget(label,1);self.metric_labels[key]=label
        toggle=QToolButton();toggle.setText("展开判定依据");toggle.setCheckable(True);layout.addWidget(toggle)
        self.summary=QPlainTextEdit("尚未执行；部分检查不等于全板通过")
        self.summary.setReadOnly(True);self.summary.setMaximumHeight(150);layout.addWidget(self.summary)
        self.summary.hide();toggle.toggled.connect(self.summary.setVisible)
        tabs=QTabWidget();self.check_tabs=tabs;layout.addWidget(tabs,1)
        self.check_table,self.check_model,proxy=table([("category","类别"),("item","项目"),("design","测量 / 设计"),("capability","要求"),("status","状态"),("message","说明")]);tabs.addTab(TablePanel(self.check_table,self.check_model,proxy),"PCB 检查")
        self.width_table,self.width_model,proxy=table([("layer","铜层"),("declared","描画宽mm"),("boundary","横截面mm"),("neck","颈宽mm"),("spacing","独立铜间距mm"),("x_mm","X mm"),("y_mm","Y mm"),("scope","范围"),("input_source","资料来源")]);tabs.addTab(TablePanel(self.width_table,self.width_model,proxy),"逐层线宽 / 颈宽")
        self.width_table.doubleClicked.connect(self._locate_width)
        self.gap_table,self.gap_model,proxy=table([("rule","检查"),("layer","层"),("status","状态"),("required_data","所需资料"),("note","说明")]);tabs.addTab(TablePanel(self.gap_table,self.gap_model,proxy),"检查缺口")
        self.net_check_table,self.net_check_model,proxy=table([("net","网络"),("expected_terminals","逻辑端子"),
            ("matched_terminals","匹配端子"),("physical_components","物理分量"),("missing_terminals","缺失端子")])
        tabs.addTab(TablePanel(self.net_check_table,self.net_check_model,proxy),"网络连接台账")
        self.execution_log=QPlainTextEdit();self.execution_log.setReadOnly(True);tabs.addTab(self.execution_log,"执行日志")
        self.execution_log.setMaximumBlockCount(2000)
        self.smt_table,self.smt_model,_=table([("label","SMT 项目"),("actual","输入"),("requirement","要求"),("status","状态"),("reason","原因")]);tabs.addTab(self.smt_table,"SMT 条件与结果")
        self.bom_check_table,self.bom_check_model,self.bom_check_proxy=table([("refdes","位号"),("part_number","BOM料号"),("footprint","设计封装"),
            ("status","位号/已提供字段"),("verification","分层验证"),("location_status","定位状态"),("issues","明确问题"),("verification_notes","尚未验证/范围")])
        tabs.addTab(TablePanel(self.bom_check_table,self.bom_check_model,self.bom_check_proxy),"BOM / 当前来源核对")
        self.bom_check_table.doubleClicked.connect(self._locate_bom)
        self.smt_fields=QPlainTextEdit();self.smt_fields.setPlaceholderText('可选工艺实测 JSON：[{"scope":"process","field":"…","value":…,"unit":"…","source":"…"}]；留空保持未知')
        self.smt_fields.textChanged.connect(self.invalidate);tabs.addTab(self.smt_fields,"SMT 已确认实测")
        self.export_table,self.export_model,_=table([("kind","BRD输出类型"),("status","状态"),("count","文件/对象数"),("path","本轮输出路径"),("note","原因 / 范围")])
        tabs.addTab(self.export_table,"BRD 导出资料")
        self.material_check_table,self.material_check_model,_=table([("item","检查"),("refdes","位号"),("pin","引脚"),("status","状态"),("issues","坐标/属性核对"),("note","网表核对")])
        tabs.addTab(self.material_check_table,"PCB补充资料核对")
        self.source_check_table,self.source_check_model,_=table([("kind","资料类型"),("path","来源"),("status","执行状态"),("verdict","该来源板厂比较"),("availability","关键输入取得"),("note","范围 / 未完成原因")])
        tabs.addTab(self.source_check_table,"资料集 / 厂商能力")
        self.joint_table,self.joint_model,proxy=table([("rule","联合检查"),("status","状态"),("scope","对象/层"),("measured","量测"),("required","要求"),("source_ids","证据来源"),("note","依据/冲突/缺口")])
        tabs.addTab(TablePanel(self.joint_table,self.joint_model,proxy),"联合分析 / 配准与电气")
        self.mapping_table,self.mapping_model,proxy=table([("kind","对象类型"),("key","对象身份"),("status","映射状态"),("source_ids","来源"),("conflicts","冲突值"),("missing_sources","缺少来源")])
        tabs.addTab(TablePanel(self.mapping_table,self.mapping_model,proxy),"跨文件对象映射")
        self.capability_evidence_table,self.capability_evidence_model,proxy=table([("label","检查项"),("source","数据来源"),("measured","量测/输入"),("required","限值"),("unit","单位"),("status","状态"),("capability_paths","厂商条款"),("complete","当前条款完成"),("missing","缺少证据")])
        tabs.addTab(TablePanel(self.capability_evidence_table,self.capability_evidence_model,proxy),"联合厂商能力证据")

    def _issues_page(self):
        layout=self._page();search=QLineEdit();search.setPlaceholderText("筛选问题；双击有坐标项目定位")
        layout.addWidget(search)
        self.issue_table,self.issue_model,self.issue_proxy=table([("item","问题"),("layer","层"),("measured","量测"),("capability","规则值"),
            ("status","状态"),("x_mm","X mm"),("y_mm","Y mm"),("note","依据")])
        self.issue_panel=TablePanel(self.issue_table,self.issue_model,self.issue_proxy)
        layout.addWidget(self.issue_panel,1);search.hide()
        self.issue_table.doubleClicked.connect(self._locate_issue)

    def _board_page(self):
        layout=self._page();bar=QHBoxLayout();layout.addLayout(bar)
        self.network_button=QPushButton("网络定位…");self.network_button.clicked.connect(self.open_network);bar.addWidget(self.network_button)
        self.render_note=QLabel("Qt 持久场景；缩放不重建图形、不先清空画布")
        bar.addWidget(self.render_note);bar.addStretch()
        self.view_source=QComboBox();self.view_source.currentIndexChanged.connect(self._select_view_source);bar.addWidget(self.view_source)
        self.board=BoardWidget();layout.addWidget(self.board,1)

    def _reports_page(self):
        layout=self._page()
        label=QLabel("导出当前有效结果。保留原报告后端及可选 Sheet，不将未获取/部分范围视为通过。\n"+BUILD_ID)
        label.setWordWrap(True);layout.addWidget(label)
        self.export_button=QPushButton("选择内容与格式并导出…");self.export_button.clicked.connect(self.export_report);layout.addWidget(self.export_button)
        self.report_state=QPlainTextEdit();self.report_state.setReadOnly(True);layout.addWidget(self.report_state,1)

    def _levels(self):
        from src.application.pcb_inputs import list_levels
        self.level.blockSignals(True);self.level.clear()
        self.level.addItems(list_levels(self.board_type.currentData(),self.factory.currentData()))
        self.level.blockSignals(False)

    def _settings_summary(self,*_args):
        self.settings_summary.setText(f"当前条件：{self.factory.currentText()} · {self.board_type.currentText()} · {self.level.currentText()}；点击展开可修改")

    def _select_view_source(self,index):
        if 0<=index<len(self.view_models):
            self.model=self.view_models[index]["model"];self.board.set_model(self.model)

    def clear_supplements(self):
        if self.tasks.pending or self.close_requested:return
        self.controller.clear_supplements()
        self.supplement_label.setText("补充资料已清除；主来源保留，可仅ODB++或仅BRD执行PCB检查。")
        self.supplement_button.setText("补充制造 / IPC / 坐标…")
        self.invalidate()

    def browse_supplement(self):
        if self.tasks.pending or self.close_requested or not self._check_license():return
        label,ok=QInputDialog.getItem(self,"补充PCB资料","各来源独立检查，不自动平移/镜像配准",["IPC-D-356 网表","器件坐标 TXT/CSV","Gerber 文件/压缩包","ODB++ Job压缩包","IPC-2581 XML"],0,False)
        if not ok:return
        kind={"IPC-D-356 网表":"ipc356","器件坐标 TXT/CSV":"coordinates","Gerber 文件/压缩包":"gerber","ODB++ Job压缩包":"odb","IPC-2581 XML":"ipc2581"}[label]
        path=QFileDialog.getOpenFileName(self,label,"","所有支持文件 (*.*)")[0]
        if path:self.load_supplement(path,kind)

    def load_supplement(self,path,kind,step=None):
        if self.tasks.pending or self.close_requested or not self._check_license():return
        if not self.imported:
            self._error("请先导入BRD、ODB++或Gerber主来源，再补充IPC/坐标/其他制造资料");return
        if len(self.supplements)>=8:self._error("补充来源最多8个，请先清除不需要的资料");return
        if any(row["source"]==str(Path(path).resolve()) for row in [self.imported,*self.supplements]):
            self._error("此来源已导入，不重复添加");return
        from src.application.pcb_materials import import_supplement
        generation=self.source_generation;self.invalidate()
        def done(record):
            if generation!=self.source_generation:return
            if record.get("status")=="needs_step":
                selected,ok=QInputDialog.getItem(self,"补充来源Step","明确选择，不混合多个Step",record["steps"],0,False)
                if ok and not self.close_requested:self.load_supplement(path,kind,selected)
                return
            self.supplements.append(record)
            text="补充："+"；".join(r["kind"]+" / "+Path(r["source"]).name for r in self.supplements)
            self.supplement_label.setText(text);self.supplement_button.setToolTip(text)
            self.supplement_button.setText(f"补充资料…（{len(self.supplements)}）")
        self.tasks.submit("supplement",lambda _:import_supplement(path,kind,step),done,self._error)

    def browse_output(self):
        if self.tasks.pending or self.close_requested or not self._check_license():return
        path=QFileDialog.getExistingDirectory(self,"选择分析输出文件夹",self.output.text())
        if path and not self.tasks.pending and not self.close_requested and self._check_license():self.output.setText(path)

    def configure_brd(self):
        if self.tasks.pending or self.close_requested or not self._check_license():return
        if self.imported and self.imported["kind"]!="brd":return
        generation=self.source_generation
        dialog=QDialog(self);dialog.setWindowTitle("BRD 分析设置");dialog.resize(620,280)
        layout=QVBoxLayout(dialog)
        note=QLabel("仅用于BRD原生数据提取及同源制造资料导出。\n留空自动查找已安装工具；导入BRD不会自动执行完整分析。")
        note.setWordWrap(True);layout.addWidget(note)
        form=QFormLayout();layout.addLayout(form)
        fields={}
        for key,label,placeholder in (("editor_path","BRD 原生工具","allegro.exe / orcadpcb.exe，留空自动发现"),
                                      ("odb_exporter","ODB++ 导出工具","可选；留空自动发现")):
            row=QWidget();bar=QHBoxLayout(row);bar.setContentsMargins(0,0,0,0)
            text=QLineEdit(self.brd_settings[key]);text.setPlaceholderText(placeholder);fields[key]=text
            bar.addWidget(text,1);browse=QPushButton("浏览…");bar.addWidget(browse)
            def choose(_checked=False,edit=text):
                path=QFileDialog.getOpenFileName(dialog,"选择已安装的BRD工具","","程序 (*.exe);;所有文件 (*)")[0]
                if path:edit.setText(path)
            browse.clicked.connect(choose);form.addRow(label,row)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if not dialog.exec() or generation!=self.source_generation or self.tasks.pending or self.close_requested or not self._check_license():return
        settings={key:text.text().strip() for key,text in fields.items()}
        if settings!=self.brd_settings:
            self.controller.set_brd_settings(settings);self.invalidate()
            self.statusBar().showMessage("BRD分析设置已更新；仅在点击执行分析后使用")

    def _notices_text(self):
        from src.application.qt_settings import third_party_notices
        try:
            return third_party_notices()
        except (OSError,ValueError) as exc:
            return "无法读取第三方组件与许可文件："+str(exc)

    def show_notices(self):
        box=QDialog(self);box.setWindowTitle("第三方许可");box.resize(900,640)
        layout=QVBoxLayout(box);text=QPlainTextEdit();text.setReadOnly(True)
        text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        text.setPlainText(self._notices_text());layout.addWidget(text)
        close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);close.rejected.connect(box.reject);layout.addWidget(close)
        box.exec()

    def _load_smt(self):
        try:
            self.smt_doc,self.smt_baseline=smt_profiles(self.smt_supplier.currentData())
            self.smt_profile.clear()
            for key,row in self.smt_doc["profiles"].items():
                self.smt_profile.addItem(row.get("label") or key,key)
        except (ValueError,OSError) as exc:
            self.smt_doc=self.smt_baseline=None
            self.statusBar().showMessage("SMT能力未加载："+str(exc))

    def _parameters(self,snapshot):
        fields=(snapshot or {}).get("fields",{})
        self.parameter_model.replace([dict(label=label,**fields.get(key,dict(value=None,unit="",source="",reason="执行后自动获取；缺资料不填默认值")))
                                      for _,key,label,_ in DFM_FIELDS])

    def invalidate(self,*_args):
        # Controller owns the state mutation; this method only re-renders.
        self.controller.invalidate_result()
        if hasattr(self,"view_source"):self.view_source.clear()
        if hasattr(self,"analysis_indicator"):self.analysis_indicator.set_state("idle")
        if self.imported and hasattr(self,"source_label"):
            self.source_label.setText(f"{self.imported['kind'].upper()}：{self.imported['source']}\n当前输入尚无有效分析结果；请执行分析。")
        if hasattr(self,"parameter_model"):
            self._parameters(None)
        if hasattr(self,"stack_model"):
            self.stack_model.replace(deepcopy((self.stackup or {}).get("rows",[])))
        if hasattr(self,"material_model"):
            self.material_model.replace(deepcopy((self.stackup or {}).get("material_stackup",[])))
        for name in ("check_model","issue_model","width_model","gap_model","smt_model","bom_check_model","net_check_model","export_model","material_check_model","source_check_model","joint_model","mapping_model","capability_evidence_model"):
            if hasattr(self,name):
                getattr(self,name).replace([])
        if hasattr(self,"board"):
            self.board.set_model(dict(layers=[],issues=[],bounds=None))
        if hasattr(self,"stack_view"):
            self.stack_view.set_model(dict(bands=[],notes=["未取得当前分析叠构"]))
            if self.stackup and self.stackup.get("rows"):
                from src.application.qt_workbench import stackup_model
                self.stack_view.set_model(stackup_model(dict(stackup=self.stackup["rows"],
                    material_stackup=self.stackup.get("material_stackup",[]),board_type=self.board_type.currentData(),
                    board_thickness_mm=self.stackup.get("board_thickness_mm"))))
        for window in list(self.network_windows):
            window.close()
        if hasattr(self,"summary"):
            self.summary.setPlainText("输入已变化；旧结果已失效，请重新执行")
            for label in self.metric_labels.values():label.setText("未执行")
        if hasattr(self,"report_state"):self.report_state.setPlainText("尚无当前有效结果")
        if hasattr(self,"export_button"):
            self._availability()

    def _availability(self,*_args):
        busy=bool(self.tasks.pending)
        self.output_button.setEnabled(not busy and self.license_valid and not self.close_requested)
        self.output.setEnabled(not busy and self.license_valid and not self.close_requested)
        self.run_button.setEnabled(bool(self.imported) and not busy and self.license_valid and not self.close_requested)
        self.import_button.setEnabled(not busy and self.license_valid and not self.close_requested)
        self.folder_button.setEnabled(not busy and self.license_valid and not self.close_requested)
        self.bom_button.setEnabled(self.license_valid and not self.close_requested and not any(k in self.tasks.pending for k in ("analysis","bom","report","import-plan","import-set")))
        self.cancel_button.setEnabled(busy)
        if hasattr(self,"task_progress"):self.task_progress.setVisible(busy)
        for name in ("stack_button","geometry_button","supplement_button","clear_supplement_button"):
            if hasattr(self,name):
                getattr(self,name).setEnabled(not busy and self.license_valid and not self.close_requested)
        self.brd_settings_button.setEnabled(not busy and self.license_valid and not self.close_requested and
                                           (not self.imported or self.imported["kind"]=="brd"))
        if hasattr(self,"export_button"):
            self.export_button.setEnabled(bool(self.result or self.smt_result) and not busy and self.license_valid and not self.close_requested)
        if hasattr(self,"network_button"):
            self.network_button.setEnabled(self.license_valid and not self.close_requested and
                                          bool((self.result or {}).get("net_inventory")) and "network-verify" not in self.tasks.pending)
        if self.close_requested and not busy:
            if not any(w.tasks.pending for w in self.network_windows):QTimer.singleShot(0,self.close)

    def _error(self,text):
        self.statusBar().showMessage(text)
        if not self.close_requested:QMessageBox.warning(self,"MPA-DFM",text)

    def browse_source(self,directory=False):
        if self.tasks.pending:
            return
        paths=[]
        if directory:path=QFileDialog.getExistingDirectory(self,"选择制造目录")
        else:
            paths=QFileDialog.getOpenFileNames(self,"导入同一产品资料（可混选BRD / Gerber / ODB++ / BOM / IPC / 坐标）", "",
                "PCB资料 (*.brd *.xml *.cvg *.art *.gbr *.gtl *.gbl *.zip *.rar *.tgz *.tar *.gz *.odb *.odb++ *.xlsx *.xlsm *.csv *.tsv *.txt *.ipc *.drl *.xln);;所有文件 (*)")[0]
            path=paths[0] if paths else ""
        if not path:
            return
        if directory and Path(path).is_dir():
            self.load_source_set([path]);return
        if self.imported:
            self.load_source_set(paths or [path]);return
        if not directory and any(Path(p).exists() for p in paths):
            # All real selections use content detection, even unusual suffixes.
            # The legacy explicit-format fallback below remains for callers.
            self.load_source_set(paths);return
        if len(paths)>1:
            # Preserve the explicit loose-film shortcut, but mixed selections
            # must use content-aware planning, not the Gerber-only parser.
            if all(Path(p).suffix.lower() in (".art",".gbr",".gtl",".gbl",".gts",".gbs",".gto",".gbo",".gtp",".gbp") for p in paths) and not self.imported:
                self.load_gerber_set(paths)
            else:self.load_source_set(paths)
            return
        if not directory and Path(path).suffix.lower() in (".brd",".xml",".cvg",".zip",".rar",".tgz",".tar",".gz",".odb",".odb++",".xlsx",".xlsm",".csv",".tsv",".txt",".ipc",".drl",".xln",".art",".gbr",".ger",".gerber",".gtl",".gbl",".gts",".gbs",".gto",".gbo",".gko",".gm1",".gtp",".gbp"):
            self.load_source_set(paths);return
        from src.application.pcb_materials import detect_primary_kind
        try:kind=detect_primary_kind(path)
        except (ValueError,OSError) as exc:self._error(str(exc));return
        if kind is None:
            label,ok=QInputDialog.getItem(self,"制造格式","请选择资料格式",["Gerber","ODB++"],0,False)
            if not ok:
                return
            kind="odb" if label=="ODB++" else "gerber"
        self.load_source(path,kind)

    def load_gerber_set(self,paths):
        if self.tasks.pending or self.close_requested or not self._check_license():return
        from src.application.pcb_materials import import_gerber_set
        if paths:self.output.setText(str(Path(paths[0]).resolve().parent))
        self.controller.reset_source_set()
        self.supplement_button.setText("补充制造 / IPC / 坐标…")
        self.stack_model.replace([]);self.material_model.replace([])
        self.bom_model.replace([]);generation=self.controller.begin_import();self.invalidate()
        self.source_label.setText("正在读取明确选择的Gerber文件集；不自动加入相邻目录文件")
        def done(record):
            if self.controller.import_stale(generation):return
            self.controller.commit_primary(record)
            self.source_label.setText(f"GERBER：已选择{len(paths)}个文件；尚未执行，可继续导入BOM/IPC/坐标")
            self.batch_mode=True
            self.input_model.replace([dict(kind="GERBER",role="主来源",path="\n".join(paths),status="已导入，待分析")])
        def failed(error):
            if not self.controller.finish_import(generation):return
            self.source_label.setText("资料导入未完成："+str(error));self._error(str(error))
        self.tasks.submit("import",lambda _:import_gerber_set(paths),done,failed)

    def load_source(self,path,kind,step=None):
        if self.tasks.pending or self.close_requested or not self._check_license():
            return
        source_path=Path(path).resolve()
        # A new primary input resets the default; subsequent manual selection
        # remains possible. Directory inputs use a sibling, never write into job.
        self.output.setText(str(source_path.parent))
        self.controller.reset_source_set()
        generation=self.controller.begin_import()
        self.bom_model.replace([])
        self.source_label.setText("正在读取："+str(path)+"；尚未确认本轮资料")
        self.supplements=[];self.supplement_label.setText("新主来源已选择；请重新导入该版IPC/坐标或其他制造补充资料。")
        self.supplement_button.setText("补充制造 / IPC / 坐标…")
        self.stack_model.replace([])
        self.material_model.replace([])
        self.invalidate()
        def done(payload):
            if self.controller.import_stale(generation):
                return
            if payload.get("status")=="needs_step":
                selected,ok=QInputDialog.getItem(self,"选择Step","不混合不同Step",payload["steps"],0,False)
                if self.controller.import_stale(generation) or self.close_requested or not self._check_license():return
                if ok and "import" not in self.tasks.pending:
                    self.tasks.submit("import",lambda progress:import_source(path,kind,selected),done,failed)
                else:
                    self.controller.finish_import(generation)
                    self.source_label.setText("未选择Step；资料尚未导入")
                return
            self.controller.commit_primary(payload)
            self.source_label.setText(f"{kind.upper()}：{payload['source']}\n已导入；尚未执行完整分析。BOM可继续导入。")
            self.statusBar().showMessage("资料已读取；点击执行分析")
            self._availability()
        def failed(error):
            if not self.controller.finish_import(generation):return
            self.source_label.setText("资料导入未完成："+str(error));self._error(str(error))
        self.tasks.submit("import",lambda progress:import_source(path,kind,step),done,failed)

    def new_source_set(self):
        if self.tasks.pending or self.close_requested:return
        if QMessageBox.question(self,"新建资料集","清空当前导入及分析结果？不会删除原始文件。")!=QMessageBox.StandardButton.Yes:return
        self.controller.reset_source_set()
        self.invalidate()
        self.input_model.replace([]);self.bom_model.replace([]);self.stack_model.replace([]);self.material_model.replace([])
        self.source_label.setText("新资料集：请选择同一产品的BRD / Gerber / ODB++及补充资料")
        self.supplement_button.setText("补充制造 / IPC / 坐标…")

    def load_source_set(self,paths):
        if not paths or self.tasks.pending or self.close_requested or not self._check_license():return
        from src.application.pcb_import_plan import plan_inputs,import_plan
        existing=deepcopy(([self.imported] if self.imported else [])+self.supplements)
        previous_primary=deepcopy(self.imported)
        # Two different BRDs never merge silently (plan_inputs rejects the
        # batch). Offer an explicit replacement that clears the former source
        # set and all results; declining keeps the current board untouched.
        replacement=brd_replacement_candidate(previous_primary,paths)
        if replacement is not None:
            replace=QMessageBox.question(self,"替换当前BRD",
                "当前资料集主来源是BRD：\n"+str(previous_primary["source"])+
                "\n\n本次选择的是另一块BRD：\n"+str(Path(replacement).resolve())+
                "\n\n同一资料集不能合并多个BRD/版本。选择“Yes/是”将清空当前来源、"
                "补充资料、BOM与全部分析结果，改为导入新BRD。",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if replace!=QMessageBox.StandardButton.Yes:
                self.source_label.setText("已取消导入新BRD；当前资料集与结果保持原BRD不变。")
                return
            self.controller.reset_source_set()
            self.input_model.replace([]);self.bom_model.replace([])
            self.stack_model.replace([]);self.material_model.replace([])
            self.supplement_button.setText("补充制造 / IPC / 坐标…")
            self.source_label.setText("已确认替换BRD：旧资料集与结果已清空；正在读取新主来源…")
            existing=[];previous_primary=None
        generation=self.controller.begin_import()
        self.invalidate()
        def failed(error):
            if not self.controller.finish_import(generation):return
            self.source_label.setText("本批导入未提交；原资料集保留，分析结果已作废："+str(error));self._error(str(error))
        def prepared(plan):
            if self.controller.import_stale(generation) or self.close_requested or not self._check_license():return
            if not plan["entries"]:
                self.controller.finish_import(generation)
                self.statusBar().showMessage("所选来源已导入，不重复添加");return
            lines=[e["kind"].upper()+"："+e["source"]+(f"（{len(e['paths'])}个明确文件）" if e.get("selected_set") else "") for e in plan["entries"]]
            dialog=QDialog(self);dialog.setWindowTitle("确认同一产品资料集");dialog.resize(780,450)
            layout=QVBoxLayout(dialog)
            layout.addWidget(QLabel("以下资料将全部参与检查并比较所选PCB板厂能力。请确认同一产品/版本；不同坐标不自动配准。"))
            preview=QPlainTextEdit("\n".join(lines)+"\n\n已有资料保留；BRD优先作为原生主来源。多个BRD或BOM不会静默合并。");preview.setReadOnly(True);layout.addWidget(preview)
            buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);layout.addWidget(buttons)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
            if not dialog.exec():
                self.controller.finish_import(generation)
                return
            if self.controller.import_stale(generation) or self.close_requested or not self._check_license():return
            steps={}
            def imported(batch):
                if self.controller.import_stale(generation) or self.close_requested or not self._check_license():return
                if batch["status"]=="needs_step":
                    for entry in batch["pending"]:
                        selected,ok=QInputDialog.getItem(self,"选择资料Step",entry["source"]+"；各Step不可混合",entry["steps"],0,False)
                        if not ok:
                            self.controller.finish_import(generation)
                            return
                        steps[entry["key"]]=selected
                    if self.controller.import_stale(generation) or self.close_requested:return
                    self.tasks.submit("import-set",lambda _:import_plan(plan,steps,batch["prepared"]),imported,failed)
                    return
                self.controller.commit_batch(batch)
                if not previous_primary:
                    original=(self.imported.get("selected_paths") or [self.imported["source"]])[0]
                    self.output.setText(str(Path(original).resolve().parent))
                expanded_films=bool(previous_primary and previous_primary.get("selected_paths")
                    and self.imported.get("selected_paths") and set(previous_primary["selected_paths"])<=set(self.imported["selected_paths"]))
                if previous_primary and previous_primary["source"]!=self.imported["source"] and not expanded_films:
                    # Confirmed stackup/options belong to the former primary.
                    self.stackup=None;self.options={};self.stack_model.replace([]);self.material_model.replace([])
                self.bom_model.replace((self.bom or {}).get("rows",[]))
                rows=[]
                for index,record in enumerate([self.imported,*self.supplements]):
                    rows.append(dict(kind=record["kind"].upper(),role="主来源" if index==0 else "补充来源（同样执行）",path="\n".join(record.get("selected_paths") or [record["source"]]),step=record.get("data",{}).get("selected_step"),status="已导入，待分析"))
                if self.bom:rows.append(dict(kind="BOM",role="器件用料核对",path=self.bom["path"],status="已导入，待分析"))
                self.input_model.replace(rows)
                self.supplement_button.setText(f"补充资料…（{len(self.supplements)}）")
                self.invalidate();self._availability()
                self.source_label.setText("资料集已导入："+"；".join(r["kind"]+" / "+Path(r["path"].splitlines()[0]).name for r in rows)+"\n尚未分析；点击执行后逐来源检查，再汇总厂商可制造性。")
            self.tasks.submit("import-set",lambda _:import_plan(plan),imported,failed)
        self.tasks.submit("import-plan",lambda _:plan_inputs(paths,existing,self.bom),prepared,failed)

    def browse_bom(self):
        if self.close_requested or not self._check_license() or any(k in self.tasks.pending for k in ("analysis","bom","report","import-plan","import-set")):
            return
        path=QFileDialog.getOpenFileName(self,"导入同版BOM","","BOM (*.csv *.tsv *.xlsx *.xlsm *.txt)")[0]
        if not path:
            return
        if self.close_requested or not self._check_license() or any(k in self.tasks.pending for k in ("analysis","bom","report","import-plan","import-set")):return
        self.bom=None;self.bom_model.replace([]);self.invalidate()
        generation=self.source_generation
        from src.application.smt_bom import inspect_bom
        def done(bom):
            # A board import may finish while BOM loads; a new source import is
            # blocked until this task completes, so no source switch is possible.
            if generation!=self.source_generation or self.close_requested:return
            self.controller.set_bom(dict(bom,path=path))
            self.invalidate()
            self.bom_model.replace(bom["rows"])
            self.statusBar().showMessage(f"BOM已读取 {len(bom['rows'])} 位号；按当前BRD或制造step分别核对，不伪称BRD身份")
        self.tasks.submit("bom",lambda progress:inspect_bom(path),done,self._error)

    def browse_stackup(self):
        if self.tasks.pending or self.close_requested or not self._check_license():
            return
        path=QFileDialog.getOpenFileName(self,"确认叠构 / Rigid CX","","JSON (*.json)")[0]
        if not path:
            return
        if self.tasks.pending or self.close_requested or not self._check_license():return
        count=(self.imported or {}).get("data",{}).get("layer_count","")
        def done(payload):
            self.controller.set_stackup(payload)
            self.invalidate()
            self.stack_model.replace(payload["rows"])
            self.material_model.replace(payload["material_stackup"])
            from src.application.qt_workbench import stackup_model
            self.stack_view.set_model(stackup_model(dict(stackup=payload["rows"],material_stackup=payload["material_stackup"],
                board_type=payload.get("board_type") or self.board_type.currentData(),board_thickness_mm=payload.get("board_thickness_mm"))))
        self.tasks.submit("stackup",lambda progress:import_stackup(path,count,""),done,self._error)

    def browse_options(self):
        if self.tasks.pending or self.close_requested or not self._check_license():
            return
        path=QFileDialog.getOpenFileName(self,"已确认工艺 / 对象配置","","JSON (*.json)")[0]
        if path and not self.tasks.pending and not self.close_requested and self._check_license():
            from src.application.qt_settings import read_options
            def done(options):
                self.controller.set_options(options);self.invalidate()
            self.tasks.submit("options",lambda progress:read_options(path),done,self._error)

    def save_pcba_reference(self):
        if self.tasks.pending or self.close_requested or not self._check_license():return
        path=QFileDialog.getSaveFileName(self,"导出PCBA检查模板（填写数据手册/对齐依据）","pcba_requirements.json","JSON (*.json)")[0]
        if not path:return
        from src.application.reports import write_pcba_reference_template
        from copy import deepcopy
        result=deepcopy(self.result)
        self.tasks.submit("pcba-template",lambda _:write_pcba_reference_template(path,result),
            lambda _:self.statusBar().showMessage("PCBA模板已保存；填写实际依据后通过工艺/对象配置导入，重新分析"),self._error)

    def save_joint_contract(self):
        if not self.imported or self.tasks.pending or self.close_requested or not self._check_license():return
        path=QFileDialog.getSaveFileName(self,"导出联合资料合同（填写板号/版本/确认依据后导入）","joint_analysis.json","JSON (*.json)")[0]
        if not path:return
        from src.application.pcb_joint_analysis import save_joint_template
        records=deepcopy([self.imported,*self.supplements]);bom_path=(self.bom or {}).get("path","")
        self.tasks.submit("joint-template",lambda _:save_joint_template(path,records,bom_path),
            lambda _:self.statusBar().showMessage("合同模板已保存；填写板号/版本、Step和配准依据，禁止凭同名确认"),self._error)

    def browse_joint_contract(self):
        if not self.imported or self.tasks.pending or self.close_requested or not self._check_license():return
        path=QFileDialog.getOpenFileName(self,"导入哈希绑定的联合资料身份/配准合同","","JSON (*.json)")[0]
        if not path:return
        from src.application.pcb_joint_analysis import read_joint_contract
        generation=self.source_generation
        def done(payload):
            if generation!=self.source_generation or self.close_requested:return
            old_paths={r["path"] for r in self.options.get("joint_contract_sources",[])}
            self.options["configuration_sources"]=[r for r in self.options.get("configuration_sources",[]) if r["path"] not in old_paths]
            self.options["joint_analysis"]=payload["contract"]
            self.options.setdefault("configuration_sources",[]).extend(payload["sources"])
            self.options["joint_contract_sources"]=payload["sources"]
            self.invalidate()
            self.statusBar().showMessage("联合合同已读取；执行时重验各来源哈希、Step和锚点，不因声明而自动判通过")
        self.tasks.submit("joint-contract",lambda _:read_joint_contract(path),done,self._error)

    def _smt_snapshot(self):
        if not self.smt_doc:
            raise ValueError("SMT能力未加载")
        from src.application.qt_settings import parse_smt_overrides
        overrides=parse_smt_overrides(self.smt_fields.toPlainText())
        key=self.smt_profile.currentData()
        if key not in self.smt_doc["profiles"]:raise ValueError("请选择有效的SMT产线")
        fields={(r["scope"],r["field"]) for r in self.smt_doc["profiles"][key]["rules"]}
        if set(overrides)-fields:raise ValueError("SMT实测包含当前产线未定义字段")
        return dict(doc=deepcopy(self.smt_doc),key=key,fields=tuple(fields),overrides=overrides,
            baseline=deepcopy(self.smt_baseline),auto_sources=True,bom_path=self.bom["path"] if self.bom else "",
            output_dir=self.output.text(),evidence_path=self.options.get('smt_evidence_path',''),
            assembly_rules_path=self.options.get('smt_assembly_rules_path',''),gerber_dir="",gerber_confirmed=False)

    def run_analysis(self):
        if not self.imported or self.tasks.pending or self.close_requested or not self._check_license():
            return
        try:
            scope=self.scope.currentText()
            smt=self._smt_snapshot() if scope!="仅 PCB" else None
        except ValueError as exc:
            self._error(str(exc));return
        self.invalidate();revision=self.revision
        self.analysis_revision=revision
        self.controller.mark_analyzing()
        self.analysis_indicator.set_state("running","正在准备分析；绿色旋转表示任务运行，不代表通过")
        self.source_label.setText(f"{self.imported['kind'].upper()}：{self.imported['source']}\n正在分析当前资料；结果完成前不显示旧结论。")
        self.execution_log.clear()
        self.execution_log.appendPlainText("捕获当前来源、板型、规则及可选BOM快照；准备后台执行")
        imported=deepcopy(self.imported)
        design=dict(copper_um=None)
        stack_sources=[]
        if self.stackup:
            design.update(stackup=deepcopy(self.stackup["rows"]),material_stackup=deepcopy(self.stackup["material_stackup"]),
                          layer_count=self.stackup["count"],_stackup_manual=True)
            if self.stackup["board_thickness_mm"] is not None:
                design["board_thickness"]=self.stackup["board_thickness_mm"]
            stack_sources=self.stackup["input_fingerprints"]
        settings=dict(factory=self.factory.currentData(),board_type=self.board_type.currentData(),level=self.level.currentText(),
            design=design,options=deepcopy(self.options),**self.brd_settings,
            output_dir=self.output.text(),step=imported.get("data",{}).get("selected_step"),stackup_sources=stack_sources,
             bom_sources=deepcopy((self.bom or {}).get("input_fingerprints",[])),supplements=deepcopy(self.supplements))
        settings["multi_source"]=self.batch_mode
        bom_path=self.bom["path"] if self.bom else ""
        def compute(progress):
            if scope=="仅 SMT":
                from src.application.qt_settings import run_smt_only
                return run_smt_only(imported,settings,smt,progress)
            return analyze_source(imported,settings,bom_path,smt,progress)
        def done(payload):
            if revision!=self.revision:
                self.statusBar().showMessage("输入变化；未采用过期结果");return
            try:
                self.accept_payload(payload)
            except Exception:
                self.invalidate()
                raise
        def failed(error):
            if not self.controller.finish_analysis(revision):return
            self.execution_log.appendPlainText("未完成："+str(error))
            self.summary.setPlainText("分析未完成："+str(error))
            self.analysis_indicator.set_state("incomplete","分析未完成 / 已取消；请查看日志")
            self.source_label.setText("分析未完成；没有当前有效结果："+str(error))
            if not self.close_requested:self._error(str(error))
        self.tasks.submit("analysis",compute,done,failed)
        self.pages.setCurrentIndex(1)

    def accept_payload(self,payload):
        if not isinstance(payload,dict) or not (payload.get("result") or payload.get("smt")):
            raise ValueError("分析没有返回有效PCB或SMT结果")
        self.controller.accept_payload(payload)
        self.view_source.blockSignals(True);self.view_source.clear()
        self.view_source.addItems([row["label"] for row in self.view_models]);self.view_source.blockSignals(False)
        if self.imported:
            self.source_label.setText(f"{self.imported['kind'].upper()}：{self.imported['source']}\n本轮分析已完成；请评审结果及覆盖缺口，不代表全板制造放行。")
        result=self.result or {}
        if result.get("source_analyses"):
            self.source_label.setText("资料集执行结束："+"；".join(r["kind"].upper()+" / "+Path(r["path"]).name+" / "+r["status"] for r in result["source_analyses"])+"\n"+result.get("verdict","")+"；逐来源见“资料集 / 厂商能力”，未完成不算通过。")
        self.source_check_model.replace([dict(row,availability=(f"{row['coverage'].get('checked',0)}/{row['coverage'].get('total',0)}（数据取得，非算法覆盖）" if row.get("coverage") else "未取得")) for row in result.get("source_analyses",[])])
        self.joint_model.replace(result.get("joint_analysis",{}).get("checks",[]))
        self.mapping_model.replace(result.get("joint_analysis",{}).get("object_mappings",[]))
        self.capability_evidence_model.replace(result.get("joint_capability_assessment",{}).get("rows",[]))
        self.check_model.replace(result.get("items",[]))
        smt_findings=[dict(r,item=r.get('label') or r.get('field'),measured=r.get('actual'),capability=r.get('requirement'),note=r.get('reason'))
            for r in (self.smt_result or {}).get('assembly_findings',[])]
        self.issue_model.replace(result.get("problem_locations",[])+smt_findings)
        self.gap_model.replace(result.get("geometry_coverage",[])+[dict(rule="network",status="review",note=g) for g in result.get("connectivity",{}).get("gaps",[])]+
            [dict(rule=r.get('check_key'),status=r.get('phase'),note=r.get('required_data')) for r in (self.smt_result or {}).get('assembly_coverage',[])])
        widths=[]
        for row in result.get("layer_measurements",[]):
            declared=row.get("min_declared_width") or {}
            boundary=row.get("min_boundary_width") or {}
            neck=row.get("min_neck_width") or {}
            spacing=row.get("min_component_spacing") or {}
            witness=neck or boundary or declared
            widths.append(dict(layer=row["layer"],declared=declared.get("width_mm"),boundary=boundary.get("measured"),
                neck=neck.get("measured"),spacing=spacing.get("measured"),x_mm=witness.get("x_mm"),y_mm=witness.get("y_mm"),scope=row["scope"],
                witness_mm=witness.get("witness_mm",[]),measurement_points={"declared":declared,"boundary":boundary,"neck":neck,"spacing":spacing}))
            widths[-1]["coordinate_frame_id"]=row.get("coordinate_frame_id") or (payload.get("model") or {}).get("coordinate_frame_id")
            widths[-1]["input_source"]=row.get("input_source") or row.get("source","")
        self.width_model.replace(widths)
        self.net_check_model.replace(result.get("connectivity",{}).get("net_summaries",[]))
        export_rows=[]
        for bundle in (result.get("manufacturing_export",{}),result.get("brd_auxiliary_export",{})):
            for kind,row in bundle.get("stages",{}).items():
                export_rows.append(dict(kind=kind,status=row["status"],count=row.get("count",len(row.get("files",[]))),
                    path=row.get("path") or row.get("directory") or "未生成",note=row.get("error") or row.get("note") or ("有导出警告，请查看日志" if row.get("warnings") else "当前BRD本轮产物")))
        self.export_model.replace(export_rows)
        self._parameters(result.get("parameter_snapshot"))
        self.stack_model.replace(result.get("stackup",[]))
        self.material_model.replace(result.get("material_stackup",[]))
        if result:
            from src.application.qt_workbench import stackup_model
            self.stack_view.set_model(stackup_model(result))
        self.smt_model.replace((self.smt_result or {}).get("items",[]))
        self.bom_check_model.replace((result.get("manufacturing_bom_analysis") or result.get("bom_analysis") or (self.smt_result or {}).get("bom_analysis") or {}).get("rows",[]))
        self.material_check_model.replace(result.get("placement_comparison",[])+result.get("ipc_terminal_comparison",[]))
        self.material_check_model.replace(self.material_check_model.rows+[dict(item="资料来源",status=row["status"],note=row["kind"]+"："+row["path"]+"；"+row["note"]) for row in result.get("pcb_material_ledger",[])])
        if self.model:
            self.board.set_model(self.model)
        text=result.get("verdict","")+"\n"+"\n".join(result.get("verdict_reasons",[]))
        if self.smt_result:
            text+="\nSMT："+self.smt_result.get("verdict","")
        if payload.get("smt_error"):
            text+="\nSMT未完成："+payload["smt_error"]
        self.summary.setPlainText(text)
        from src.application.overall_analysis import combined_summary
        code=result.get("verdict_code","")
        verdict=(combined_summary(result,self.smt_result) if result and self.smt_result else
                 {"fail":"不通过","review":"需复核","pass":"满足当前条件"}.get(code,(self.smt_result or {}).get("verdict","未完成")))
        if payload.get("smt_error") and code!="fail":verdict="SMT未完成，需复核"
        self.metric_labels["verdict"].setText("结论："+verdict)
        self.metric_labels["verdict"].setWordWrap(True)
        smt_items=(self.smt_result or {}).get("items",[])
        pcb_ids={r.get('finding_id') for r in result.get('problem_locations',[]) if r.get('finding_id')}
        extra_smt=[r for r in smt_findings if r.get('finding_id') not in pcb_ids]
        failure_count=result.get("error_count",0)+sum(r.get("status")=="fail" for r in smt_items+extra_smt)
        review_count=result.get("warning_count",0)+sum(r.get("status") in ("review","warn_limit","missing") for r in smt_items+extra_smt)
        self.metric_labels["fail"].setText(f"不符合：{failure_count}")
        self.metric_labels["review"].setText(f"候选 / 待复核：{review_count}")
        self.metric_labels["layers"].setText(f"逐层量测：{len(widths)} 层")
        self.report_state.setPlainText(text)
        self.statusBar().showMessage("执行结束；请评审明确不符合项、部分范围和未获取资料")
        self.analysis_indicator.set_state("complete","执行结束；橙色表示流程结束，不代表制造通过")
        self._availability()

    def _locate_issue(self,index):
        mapped=self.issue_proxy.mapToSource(index)
        if not mapped.isValid():return
        row=self.issue_model.rows[mapped.row()]
        if row.get("x_mm") is not None and row.get("y_mm") is not None and self.model:
            owner=row.get("coordinate_source")
            if owner and self.model.get("source")!=owner:
                self.statusBar().showMessage("此问题属于另一来源；请切换对应底图，不混用器件坐标")
                return
            frame=row.get("coordinate_frame_id") or row.get("source_id")
            active_frame=self.model.get("coordinate_frame_id")
            if frame and active_frame and frame!=active_frame:
                self.statusBar().showMessage("此问题属于另一制造来源坐标系；未叠加到当前底图")
                return
            witness=row.get("witness_mm",[]) if len(set(row.get("witness_layers",[])))<=1 else []
            self._verified_focus(row["x_mm"],row["y_mm"],witness)

    def _locate_bom(self,index):
        mapped=self.bom_check_proxy.mapToSource(index)
        if not mapped.isValid():return
        row=self.bom_check_model.rows[mapped.row()]
        if row.get("placement_applicable") is False:
            self.statusBar().showMessage("无板上位置，不适用");return
        if row.get("x_mm") is None or row.get("y_mm") is None:
            self.statusBar().showMessage("未取得唯一器件坐标；位号/料号核对无需Gerber");return
        source=row.get("comparison_source") or (self.result or {}).get("input_brd")
        # Match the explicit owner, not the currently selected (possibly unrelated) board.
        candidates=[(i,r["model"]) for i,r in enumerate(self.view_models)
                    if source and r["model"].get("source")==source]
        if len(candidates)!=1:
            self.statusBar().showMessage("没有唯一同来源底图；保留器件原始坐标，不叠加到其他来源");return
        self.view_source.setCurrentIndex(candidates[0][0])
        self._verified_focus(row["x_mm"],row["y_mm"])

    def _locate_width(self,index):
        proxy=self.width_table.model()
        mapped=proxy.mapToSource(index)
        if not mapped.isValid():return
        row=self.width_model.rows[mapped.row()]
        if row.get("coordinate_frame_id") and self.model and row["coordinate_frame_id"]!=self.model.get("coordinate_frame_id"):
            self.statusBar().showMessage("量测属于另一来源，请先切换对应底图；未混用坐标")
            return
        key=self.width_model.columns[index.column()][0]
        point=row.get("measurement_points",{}).get(key) or row
        if self.model and point.get("x_mm") is not None and point.get("y_mm") is not None:
            self._verified_focus(point["x_mm"],point["y_mm"],point.get("witness_mm",[]))

    def _verified_focus(self,x,y,witness=()):
        if not self.result or self.close_requested or not self._check_license():return
        from src.application.pcb_workflow import verify_analysis_sources
        snapshot=self.result;revision=self.revision;active_model=self.model
        def done(_):
            if revision==self.revision and self.result is snapshot and self.model is active_model:
                self.pages.setCurrentIndex(3);self.board.view.focus_point(x,y,witness)
        def failed(error):
            if revision==self.revision:
                self.invalidate();self._error("问题定位来源已变化："+str(error))
        self.tasks.submit("locate-verify",lambda progress:verify_analysis_sources(snapshot),done,failed)

    def open_network(self):
        if self.close_requested or not self._check_license():return
        inv=(self.result or {}).get("net_inventory")
        if inv:
            from src.application.pcb_workflow import verify_analysis_sources
            snapshot=self.result;revision=self.revision
            def done(_):
                if revision!=self.revision or self.result is not snapshot:
                    return
                dialog=NetworkDialog(inv,self)
                dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose,True)
                self.network_windows.append(dialog)
                dialog.destroyed.connect(lambda *_:self.network_windows.remove(dialog) if dialog in self.network_windows else None)
                dialog.tasks.changed.connect(self._availability)
                dialog.show()
            def failed(error):
                if revision==self.revision and self.result is snapshot:
                    self.invalidate();self._error("网络来源已失效："+str(error))
            self.tasks.submit("network-verify",lambda progress:verify_analysis_sources(snapshot),done,failed)

    def export_report(self):
        if self.tasks.pending or self.close_requested or not self._check_license():
            return
        # Capture before either modal dialog: timers/signals can invalidate the
        # live result while the user is choosing sheets or an output file.
        pcb,smt=deepcopy(self.result),deepcopy(self.smt_result)
        revision=self.revision
        if not (pcb or smt):return
        from src.application.reports import export_report,delivery_report_name,report_source
        source=report_source(pcb,smt) or (self.imported or {}).get("source","")
        default_path=str(Path(self.output.text())/delivery_report_name(source))
        options=self._report_options(pcb,smt)
        if not options["dialog"].exec():return
        path=QFileDialog.getSaveFileName(self,"导出报告",default_path,"Excel (*.xlsx);;CSV (*.csv);;JSON (*.json);;HTML (*.html)")[0]
        if not path or self.tasks.pending or self.close_requested or not self._check_license():return
        content={key:options["content"].is_checked(index) for index,key in enumerate(options["content_keys"])}
        selected=[title for index,title in enumerate(options["sheet_titles"]) if options["sheets"].is_checked(index)]
        keep=[] if content["low_priority"] else [
            key for index,key in enumerate(options["low_keys"]) if options["low"].is_checked(index)]
        meta=dict(board_name=(pcb or {}).get("analyzed_design",{}).get("board_name") or Path(source).stem,report_sheets=selected,
                    report_style="delivery_v3",
                  report_layout=options["layout"].currentData(),report_content=content,
                   hide_low_priority=not content["low_priority"],report_keep_low_priority=keep)
        meta['solution_guides']=True
        report_kind=options["kind"].currentData()
        def done(paths):
            message="已导出开始选择时的结果快照；不代表当前输入" if revision!=self.revision else "已导出当前结果"
            self.report_state.setPlainText(message+"：\n"+"\n".join(paths))
        self.tasks.submit("report",lambda progress:export_report(report_kind,path,pcb,smt,meta),done,self._error)

    def _report_options(self,pcb,smt):
        """Build the report-options dialog and return its live widgets.

        Kept separate from :meth:`export_report` so the selection widgets (and
        the Shift/right-click range behaviour) can be tested without a modal
        loop or a real save path.
        """
        from src.application.reports import OPTIONAL_SHEET_TITLES,CONTENT_OPTIONS
        from src.application.report_options import low_priority_choices
        dialog=QDialog(self);dialog.setWindowTitle("选择报告内容");dialog.resize(640,760)
        layout=QVBoxLayout(dialog)
        kind=QComboBox()
        if pcb:kind.addItem("PCB","pcb")
        if smt:kind.addItem("SMT","smt")
        if pcb and smt:kind.addItem("PCB + SMT","dfm")
        layout.addWidget(kind)
        report_layout=QComboBox()
        report_layout.addItem("简洁评审：总览＋全部位置表＋每类代表双图","concise")
        report_layout.addItem("详细评审：全部位置表＋逐位置定位/细节图","detailed")
        report_layout.addItem("工程审计：原完整能力/来源与可选Sheet","engineering")
        report_layout.addItem("Pin引脚问题：明确位号/Pin＋独立复核表＋局部证据","pin")
        report_layout.setCurrentIndex(report_layout.findData("pin"))
        layout.addWidget(report_layout)
        tabs=QTabWidget();layout.addWidget(tabs,1)

        content_keys=[key for key,_,_ in CONTENT_OPTIONS]
        content_list=CheckListWidget()
        for _key,label,default in CONTENT_OPTIONS:content_list.add_option(label,default)
        content_tab=QWidget();content_layout=QVBoxLayout(content_tab)
        content_buttons=QHBoxLayout();content_layout.addLayout(content_buttons)
        content_open=QPushButton("一键打开全部");content_close=QPushButton("一键关闭全部")
        content_open.clicked.connect(lambda:content_list.set_all(True))
        content_close.clicked.connect(lambda:content_list.set_all(False))
        content_buttons.addWidget(content_open);content_buttons.addWidget(content_close);content_buttons.addStretch()
        content_layout.addWidget(content_list,1)
        content_layout.addWidget(QLabel("点击切换；Shift+点击或Shift+右击可按范围连续切换。"))
        tabs.addTab(content_tab,"报告内容")

        sheet_titles=list(OPTIONAL_SHEET_TITLES)
        sheets=CheckListWidget()
        for title in sheet_titles:sheets.add_option(title,True)
        sheet_tab=QWidget();sheet_layout=QVBoxLayout(sheet_tab)
        sheet_buttons=QHBoxLayout();sheet_layout.addLayout(sheet_buttons)
        sheet_open=QPushButton("一键打开全部");sheet_close=QPushButton("一键关闭全部")
        sheet_open.clicked.connect(lambda:sheets.set_all(True))
        sheet_close.clicked.connect(lambda:sheets.set_all(False))
        sheet_buttons.addWidget(sheet_open);sheet_buttons.addWidget(sheet_close);sheet_buttons.addStretch()
        sheet_layout.addWidget(sheets,1)
        sheet_layout.addWidget(QLabel("仅工程审计布局使用可选 Sheet；简洁/详细评审忽略此页。"))
        tabs.addTab(sheet_tab,"可选 Sheet")

        low_pairs=low_priority_choices(pcb,smt)
        low_keys=[key for key,_text in low_pairs]
        low=CheckListWidget()
        for _key,text in low_pairs:low.add_option(text,False)
        low_tab=QWidget();low_layout=QVBoxLayout(low_tab)
        low_buttons=QHBoxLayout();low_layout.addLayout(low_buttons)
        low_open=QPushButton("一键打开全部");low_close=QPushButton("一键关闭全部")
        low_open.clicked.connect(lambda:low.set_all(True))
        low_close.clicked.connect(lambda:low.set_all(False))
        low_buttons.addWidget(low_open);low_buttons.addWidget(low_close);low_buttons.addStretch()
        low_layout.addWidget(low,1)
        low_note=QLabel("默认不输出低优先级；勾选单项后只输出所选。"
                        "若“报告内容”勾选低优先级问题点，则全部输出。")
        low_note.setWordWrap(True);low_layout.addWidget(low_note)
        tabs.addTab(low_tab,"低优先级单项")

        def sync_low_tab(*_args):
            all_low=content_list.is_checked(content_keys.index("low_priority"))
            tabs.setTabEnabled(2,bool(low_keys) and not all_low)
            if not low_keys:low_note.setText("当前结果没有低优先级问题。")
        def sync_sheet_tab(*_args):
            tabs.setTabEnabled(1,report_layout.currentData()=="engineering")
        content_list.checkedChanged.connect(sync_low_tab)
        report_layout.currentIndexChanged.connect(sync_sheet_tab)
        sync_low_tab();sync_sheet_tab()

        note=QLabel("默认Pin引脚报告：仅明确位号/Pin进入问题表；候选单列待复核，不按最近器件猜Pin。"
                    "无Pin的全板检查/资料提示归分析依据；工程审计与JSON仍保留全部原始记录。\n"
                    "低优先级（低 / Info）默认不输出；可在“低优先级单项”页勾选要保留的条目。"
                    "问题明细关闭后 Issue summary 保留但不出 Issue 页。\n"
                    "评审版默认只输出所选内容；工程审计版仍输出全部能力/来源页，但问题/明细/IPC/BOM/坐标/清单按所选内容（Info 页始终移除）。\n"
                    "Excel/HTML 应用内容选择；CSV/TXT/JSON 仍为完整快照。图片预算200张，未出图位置明确标注。")
        note.setWordWrap(True);layout.addWidget(note)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        return dict(dialog=dialog,kind=kind,layout=report_layout,content=content_list,content_keys=content_keys,
                    sheets=sheets,sheet_titles=sheet_titles,low=low,low_keys=low_keys)

    def _check_license(self):
        if not self.license_valid:return False
        if self.context is None:
            return True  # UI unit tests only; launch always supplies context.
        from src.infrastructure.runtime_license import require_current_license
        try:
            require_current_license(self.context.deployment["license"])
            return True
        except ValueError:
            self.license_valid=False
            self.invalidate()
            self.tasks.cancel();self.run_button.setEnabled(False);self.export_button.setEnabled(False)
            self.statusBar().showMessage("授权不可用；任务已取消，未发布新结果")
            return False

    def closeEvent(self,event):
        for window in list(self.network_windows):window.close()
        if self.tasks.pending or any(w.tasks.pending for w in self.network_windows):
            self.close_requested=True
            self.tasks.cancel()
            self.statusBar().showMessage("正在取消本程序任务；完成收尾后自动关闭")
            event.ignore()
        else:
            self.license_timer.stop()
            event.accept()

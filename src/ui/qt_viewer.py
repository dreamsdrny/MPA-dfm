"""Persistent Qt scene and buffered raster viewport; zoom never clears geometry."""
from PySide6.QtCore import Qt, QRectF, Signal, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QBrush, QKeySequence
from PySide6.QtWidgets import (QGraphicsView,QGraphicsScene,QGraphicsPathItem,
    QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,QListWidget,QListWidgetItem,QSplitter,QGraphicsItem,QComboBox)
from PySide6.QtGui import QShortcut


COLORS={"copper":"#b7791f","mask":"#0d9488","paste":"#64748b","silkscreen":"#7c3aed", "outline":"#334155","drill":"#ef4444"}
COPPER_COLORS=("#b7791f","#2563eb","#16a34a","#c026d3","#0891b2","#d97706")


def layer_path(layer):
    path=QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for polygon in layer.get("polygons",[]):
        for ring in polygon:
            if not ring:
                continue
            path.moveTo(ring[0][0],-ring[0][1])
            for x,y in ring[1:]:
                path.lineTo(x,-y)
            path.closeSubpath()
    for line in layer.get("lines",[]):
        if line:
            path.moveTo(line[0][0],-line[0][1])
            for x,y in line[1:]:
                path.lineTo(x,-y)
    return path


class BoardView(QGraphicsView):
    coordinates=Signal(float,float)
    scaleChanged=Signal(float)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#ffffff"))
        self.setRenderHints(QPainter.RenderHint.Antialiasing|QPainter.RenderHint.TextAntialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        # Never use the global cursor position for toolbar zoom/fullscreen.
        # It may be outside this viewport (e.g. over a toolbar or another app).
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setMouseTracking(True)
        self.layer_items={}
        self.marker_items=[]
        self.fit_mode=True
        self.model=None
        self.highlight_item=None
        self.witness_item=None
        self.highlight_center=None
        self._extent=QRectF()
        self.empty_label=QLabel("尚未载入版图\n请导入资料并执行分析",self.viewport())
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter);self.empty_label.setWordWrap(True)
        self.empty_label.setStyleSheet("background:white;color:#64748b;font-size:14px;")
        self.empty_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty_label.setGeometry(self.viewport().rect().adjusted(12,12,-12,-12))

    def set_model(self,model):
        # Atomic scene replacement on new source/result only, not navigation.
        scene=QGraphicsScene(self)
        items={}
        markers=[]
        copper_number=0
        for layer in (model or {}).get("layers",[]):
            family=str(layer.get("role","")).removeprefix("odb/").split("_")[0]
            item=QGraphicsPathItem(layer_path(layer))
            if layer["name"] in items:raise ValueError("显示层名称重复，拒绝覆盖图层控件")
            color=QColor(COPPER_COLORS[copper_number%len(COPPER_COLORS)] if family=="copper" else COLORS.get(family,"#475569"))
            if family=="copper":copper_number+=1
            color.setAlpha(170)
            pen=QPen(color)
            pen.setCosmetic(True)
            pen.setWidthF(.7)
            item.setPen(pen)
            item.setBrush(QBrush(color) if layer.get("polygons") and family!="outline" else QBrush(Qt.BrushStyle.NoBrush))
            if family=="outline":
                item.setZValue(5)
            item.setVisible(layer.get("visible",True))
            item.setToolTip(layer["name"]+" · "+str(layer.get("role","")))
            scene.addItem(item)
            items[layer["name"]]=item
        for marker in (model or {}).get("issues",[]):
            x,y=marker["x_mm"],-marker["y_mm"]
            path=QPainterPath()
            path.moveTo(-5,0);path.lineTo(5,0)
            path.moveTo(0,-5);path.lineTo(0,5)
            item=scene.addPath(path,QPen(QColor("#dc2626"),0))
            item.setPos(x,y)
            item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations,True)
            item.setZValue(20)
            item.setToolTip(marker.get("label",""))
            markers.append((marker.get("layer"),item))
        bounds=(model or {}).get("bounds")
        extent=QRectF(bounds[0],-bounds[3],max(bounds[2]-bounds[0],.01),max(bounds[3]-bounds[1],.01)) if bounds else scene.itemsBoundingRect()
        if extent.isEmpty():
            extent=QRectF(0,0,10,10)
        self.empty_label.setVisible(not items)
        self.empty_label.setGeometry(self.viewport().rect().adjusted(12,12,-12,-12))
        self.empty_label.raise_()
        margin=max(extent.width(),extent.height())*.06
        self._extent=extent.adjusted(-margin,-margin,margin,margin)
        scene.setSceneRect(self._extent.adjusted(-extent.width()*5,-extent.height()*5,extent.width()*5,extent.height()*5))
        old=self.scene()
        self.setScene(scene)
        self.layer_items=items
        self.marker_items=markers
        self.model=model
        self.highlight_item=None
        self.witness_item=None
        self.highlight_center=None
        if old is not None:
            old.deleteLater()
        self._sync_marker_visibility()
        self.fit()

    def set_layer_visible(self,name,visible):
        """Hide/show one display layer together with markers that belong to it.

        Issue markers are scene overlays rather than layer paths, so hiding the
        layer path alone used to leave red crosses floating on the board.  A
        marker without a matching display layer follows the global layer state
        instead of pretending its layer is still visible.
        """
        item=self.layer_items.get(name)
        if item is not None:
            item.setVisible(bool(visible))
        self._sync_marker_visibility()

    def _sync_marker_visibility(self):
        visible={name for name,item in self.layer_items.items() if item.isVisible()}
        for layer,item in self.marker_items:
            item.setVisible(layer in visible if layer in self.layer_items else bool(visible))

    def fit(self):
        self.fit_mode=True
        self.resetTransform()
        self.fitInView(self._extent,Qt.AspectRatioMode.KeepAspectRatio)
        self.center_exact(self._extent.center())
        self.scaleChanged.emit(self.transform().m11())

    def zoom(self,factor,anchor=None):
        import math
        if not isinstance(factor,(int,float)) or not math.isfinite(factor) or factor<=0:
            return
        scale=self.transform().m11()*factor
        if .01<=scale<=100000:
            cursor=anchor is not None
            anchor=anchor or QPointF(self.viewport().width()/2,self.viewport().height()/2)
            before=self.viewportTransform().inverted()[0].map(anchor)
            self.fit_mode=False
            self.scale(factor,factor)
            if cursor:
                after=self.viewportTransform().inverted()[0].map(anchor)
                center=self.scene_center()
                self.center_exact(center+before-after)
            else:
                self.center_exact(before)
            self.scaleChanged.emit(scale)

    def wheelEvent(self,event):
        # Explicit toolbar zoom only; ordinary wheel input must not zoom.
        event.accept()

    def mouseMoveEvent(self,event):
        p=self.mapToScene(event.position().toPoint())
        self.coordinates.emit(p.x(),-p.y())
        super().mouseMoveEvent(event)

    def mousePressEvent(self,event):
        self.fit_mode=False
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self,event):
        self.fit();event.accept()

    def resizeEvent(self,event):
        center=self.scene_center()
        super().resizeEvent(event)
        self.empty_label.setGeometry(self.viewport().rect().adjusted(12,12,-12,-12))
        if self.fit_mode:
            self.fitInView(self._extent,Qt.AspectRatioMode.KeepAspectRatio)
            self.center_exact(self._extent.center())
        else:
            self.center_exact(center)
        self.scaleChanged.emit(self.transform().m11())

    def scene_center(self):
        return self.viewportTransform().inverted()[0].map(QPointF(self.viewport().width()/2,self.viewport().height()/2))

    def center_exact(self,point):
        self.centerOn(point)
        # QGraphicsView scrollbars round to integer pixels. Preserve the
        # fractional remainder in the transform to avoid repeated zoom drift.
        actual=self.scene_center()
        self.translate(actual.x()-point.x(),actual.y()-point.y())

    def showEvent(self,event):
        super().showEvent(event)
        if self.fit_mode:
            QTimer.singleShot(0,self._fit_if_requested)

    def _fit_if_requested(self):
        if self.fit_mode:self.fit()

    def focus_point(self,x,y,witness=()):
        self.fit_mode=False
        current=self.mapToScene(self.viewport().rect()).boundingRect()
        if current.width()>12:
            self.fitInView(QRectF(x-6,-y-6,12,12),Qt.AspectRatioMode.KeepAspectRatio)
        self.center_exact(QPointF(x,-y))
        self.scaleChanged.emit(self.transform().m11())
        if self.highlight_item is not None:
            self.scene().removeItem(self.highlight_item)
        if self.witness_item is not None:
            self.scene().removeItem(self.witness_item)
            self.witness_item=None
        self.highlight_item=self.scene().addEllipse(-7,-7,14,14,QPen(QColor("#dc2626"),2))
        self.highlight_item.setPos(x,-y)
        self.highlight_item.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations,True)
        self.highlight_item.setZValue(100)
        self.highlight_center=(x,y)
        if len(witness)==2:
            a,b=witness
            pen=QPen(QColor("#dc2626"),2);pen.setCosmetic(True);pen.setStyle(Qt.PenStyle.DashLine)
            self.witness_item=self.scene().addLine(a[0],-a[1],b[0],-b[1],pen)
            self.witness_item.setZValue(99)


class BoardWidget(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self._fullscreen=False
        self._previous_state=None
        self._hidden_layers=set()
        self._pressed_layer=None
        layout=QVBoxLayout(self)
        toolbar=QHBoxLayout()
        self.view_buttons={}
        for label,callback in (("适应视图",lambda:self.view.fit()),("放大 +",lambda:self.view.zoom(1.25)),
                                ("缩小 −",lambda:self.view.zoom(.8)),("全屏 F11",self.toggle_fullscreen)):
            button=QPushButton(label);button.clicked.connect(callback);toolbar.addWidget(button)
            self.view_buttons[label]=button
        self.cursor_label=QLabel("X —  Y — mm")
        toolbar.addStretch()
        layout.addLayout(toolbar)
        secondary=QHBoxLayout();layout.addLayout(secondary)
        self.scale_label=QLabel("比例：未载入")
        secondary.addWidget(self.scale_label);secondary.addStretch();secondary.addWidget(self.cursor_label)
        self.note=QLabel("随窗口自动适应 · 按钮缩放 / 拖动平移 / 双击适应；鼠标滚轮不缩放，显示简化不参与量测")
        self.note.setWordWrap(True);layout.addWidget(self.note)
        splitter=QSplitter()
        self.layers=QListWidget();self.layers.setMaximumWidth(220);self.layers.setMinimumWidth(110)
        self.layers.setToolTip("点击图层行或复选框切换显示；关闭的图层及其问题标记一起隐藏")
        splitter.addWidget(self.layers)
        self.view=BoardView();splitter.addWidget(self.view);splitter.setStretchFactor(1,1)
        splitter.setSizes([180,900])
        layout.addWidget(splitter,1)
        self.layers.itemChanged.connect(self._toggle_layer)
        self.layers.itemPressed.connect(self._remember_pressed_layer)
        self.layers.itemClicked.connect(self._click_layer)
        self.layer_mode=QComboBox();self.layer_mode.addItems(["全部图层","仅铜层","全部隐藏"])
        secondary.insertWidget(0,self.layer_mode)
        self.layer_mode.currentIndexChanged.connect(self._layer_mode)
        # activated fires even when the user picks the item that is already
        # current, so choosing “全部图层” after manually hiding every row works.
        self.layer_mode.activated.connect(self._layer_mode)
        self.view.coordinates.connect(lambda x,y:self.cursor_label.setText(f"X {x:.4f}  Y {y:.4f} mm"))
        self.view.scaleChanged.connect(lambda value:self.scale_label.setText(f"{value:.2f} px/mm"))
        for key,callback in (("F11",self.toggle_fullscreen),("Escape",self.exit_fullscreen)):
            shortcut=QShortcut(QKeySequence(key),self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback)

    def set_model(self,model):
        model=model or {}
        layers=model.get("layers",[])
        self._hidden_layers.intersection_update({row["name"] for row in layers})
        self.layer_mode.blockSignals(True);self.layer_mode.setCurrentIndex(0);self.layer_mode.blockSignals(False)
        self.layers.blockSignals(True)
        self.layers.clear()
        for layer in layers:
            item=QListWidgetItem(layer["name"])
            hidden=layer["name"] in self._hidden_layers or not layer.get("visible",True)
            item.setCheckState(Qt.CheckState.Unchecked if hidden else Qt.CheckState.Checked)
            self.layers.addItem(item)
        self.layers.blockSignals(False)
        self.view.set_model(model)
        for name in self._hidden_layers:
            self.view.set_layer_visible(name,False)
        self.cursor_label.setText("X —  Y — mm")
        self.note.setText("随窗口自动适应 · 滚轮不缩放；"+model.get("display_note","")+"；"+"；".join(model.get("notes",[])))

    def _remember_pressed_layer(self,item):
        self._pressed_layer=(item,item.checkState())

    def _click_layer(self,item):
        # Clicking the row text toggles the layer, matching the old list
        # behaviour.  A checkbox click already changed the state before
        # itemClicked, so do not undo it.
        pressed,self._pressed_layer=self._pressed_layer,None
        if pressed and pressed[0] is item and pressed[1]==item.checkState():
            item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked
                               else Qt.CheckState.Checked)

    def _toggle_layer(self,item):
        name=item.text();visible=item.checkState()==Qt.CheckState.Checked
        if visible:self._hidden_layers.discard(name)
        else:self._hidden_layers.add(name)
        self.view.set_layer_visible(name,visible)

    def _layer_mode(self,index):
        roles={r["name"]:r.get("role","") for r in (self.view.model or {}).get("layers",[])}
        for i in range(self.layers.count()):
            item=self.layers.item(i)
            shown=index==0 or index==1 and "copper" in roles.get(item.text(),"")
            item.setCheckState(Qt.CheckState.Checked if shown else Qt.CheckState.Unchecked)

    def toggle_fullscreen(self):
        window=self.window()
        if self._fullscreen:
            self.exit_fullscreen()
        else:
            self._previous_state=window.windowState()
            self._previous_geometry=window.saveGeometry()
            self._previous_center=self.view.scene_center()
            window.showFullScreen()
            self._fullscreen=True

    def exit_fullscreen(self):
        if self._fullscreen:
            self.window().setWindowState(self._previous_state or Qt.WindowState.WindowNoState)
            self.window().restoreGeometry(self._previous_geometry)
            self._fullscreen=False
            center=self._previous_center
            QTimer.singleShot(0,lambda:self.view.fit() if self.view.fit_mode else self.view.center_exact(center))

"""Qt section rendering using the same explicit Rigid/Flex material model."""
from PySide6.QtCore import Qt,QRectF
from PySide6.QtGui import QColor,QPen,QBrush
from PySide6.QtWidgets import QGraphicsView,QGraphicsScene
from src.ui.qt_theme import MUTED,BORDER


class StackupView(QGraphicsView):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("white"))

    def set_model(self,model):
        scene=QGraphicsScene(self)
        y=20
        title=scene.addText(model.get("board_type_label","")+" · 设计叠构，未知不补材料或厚度")
        title.setPos(15,y);y+=40
        colors={"copper":"#c58b32","dielectric":"#d7e6d4","mask":"#b4dcd5","coverlay":"#e4bd6b",
                "adhesive":"#f5deb5","stiffener":"#bac6d5","finish":"#fde68a"}
        for band in model.get("bands",[]):
            thickness=band.get("thickness_um")
            height=max(16,min(100,thickness*.15)) if thickness is not None else 22
            pen=QPen(QColor(MUTED))
            if thickness is None:pen.setStyle(Qt.PenStyle.DashLine)
            color=QColor(colors.get(band["kind"],BORDER))
            if thickness is None:color.setAlpha(90)
            width=180 if band["kind"]=="stiffener" else 310
            scene.addRect(QRectF(20,y,width,height),pen,QBrush(color))
            text=band["label"]+"  ·  "+(f"{thickness:g} um" if thickness is not None else "未获取")
            if band.get("scope"):text+="  局部："+band["scope"]
            label=scene.addText(text);label.setPos(350,y-3)
            label.setToolTip(band.get("source",""))
            y+=height+12
        for note in model.get("notes",[]):
            item=scene.addText(note);item.setTextWidth(850);item.setPos(20,y);y+=item.boundingRect().height()+4
        scene.setSceneRect(scene.itemsBoundingRect().adjusted(-10,-10,10,10))
        old=self.scene();self.setScene(scene)
        if old:old.deleteLater()

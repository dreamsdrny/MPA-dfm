"""Gray task frame with green activity; orange means ended, not DFM PASS."""
from PySide6.QtCore import Qt,QTimer,QRectF
from PySide6.QtGui import QColor,QPainter,QPen
from PySide6.QtWidgets import QWidget
from src.ui.qt_theme import SURFACE_ALT,BORDER,TEXT,COMPLETE,RUNNING,RADIUS


class AnalysisIndicator(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.state="idle";self.angle=0;self.caption="等待执行"
        self.setMinimumHeight(40)
        self.timer=QTimer(self);self.timer.setInterval(60);self.timer.timeout.connect(self._tick)

    def _tick(self):
        self.angle=(self.angle+18)%360;self.update()

    def set_state(self,state,caption=""):
        if state not in ("idle","running","complete","incomplete"):raise ValueError("未知分析进度状态")
        self.state=state;self.caption=caption or {"idle":"等待执行","running":"正在分析","complete":"执行结束，请评审结果","incomplete":"未完成，请查看日志"}[state]
        if state=="running":self.timer.start()
        else:self.timer.stop()
        self.setAccessibleName(self.caption);self.setToolTip(self.caption);self.update()

    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(self.rect()).adjusted(1,1,-1,-1)
        painter.setPen(QPen(QColor(BORDER),1));painter.setBrush(QColor(SURFACE_ALT));painter.drawRoundedRect(rect,RADIUS,RADIUS)
        if self.state=="complete":
            painter.setBrush(QColor(COMPLETE));painter.setPen(Qt.PenStyle.NoPen);painter.drawRoundedRect(rect,RADIUS,RADIUS)
        if self.state=="running":
            pen=QPen(QColor(RUNNING),3);pen.setCapStyle(Qt.PenCapStyle.RoundCap);painter.setPen(pen)
            painter.drawArc(QRectF(12,10,20,20),self.angle*16,260*16)
        painter.setPen(QColor(TEXT))
        text=painter.fontMetrics().elidedText(self.caption,Qt.TextElideMode.ElideRight,max(0,self.width()-52))
        painter.drawText(rect.adjusted(42,0,-8,0),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,text)

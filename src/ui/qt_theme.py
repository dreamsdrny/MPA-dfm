"""Design tokens and the application stylesheet: one source of truth.

Cool blue-tinted neutrals for a technical review tool, a single blue accent
for primary actions and selection, and semantic colors reserved for verdicts.
Every hand-painted widget (indicator, stackup, tables) reads the same tokens
so QSS-styled and QPainter-drawn controls stay visually identical.

Hard acceptance constraints encoded here on purpose:
- board viewport stays white (scene brush, not QSS)
- completion indicator stays orange, running stays green (not DFM pass/fail)
- verdict colors fail/warn/pass belong to the domain, not the theme.
"""

# ── 中性阶（冷蓝调，技术工具方向） ──────────────────────────────
BG = "#f6f8fb"            # 应用底色
SURFACE = "#ffffff"        # 卡片/输入表面
SURFACE_ALT = "#f1f5fa"    # 表头、交替行、进度底槽
BORDER = "#d9e2ee"         # 常规描边
BORDER_STRONG = "#b9c7da"  # 悬停描边
TEXT = "#1b2a41"           # 主文字
MUTED = "#5b6b83"          # 次文字
FAINT = "#94a3b8"          # 禁用文字
TINT = "#eaf1ff"           # 主色淡染（悬停/选中面）

# ── 唯一主色 ────────────────────────────────────────────────────
ACCENT = "#2563eb"         # 主操作/选中
ACCENT_HOVER = "#1d4ed8"
ACCENT_PRESS = "#1e40af"
ACCENT_SOFT = "#dbeafe"    # 行选中底

# ── 语义色（与判定/进度口径绑定，不做装饰用） ───────────────────
FAIL = "#b91c1c"
WARN = "#b45309"
PASS = "#15803d"
COMPLETE = "#f59e0b"       # 执行结束（橙色，不代表通过）
RUNNING = "#16a34a"        # 任务运行中（绿色旋转）

# ── 标度 ────────────────────────────────────────────────────────
RADIUS = 6                 # 统一圆角（按钮/输入/卡片/进度）
FONT_SIZE = 12             # 基准字号

QSS = f"""
QMainWindow,QWidget {{ background:{BG};color:{TEXT};font-size:{FONT_SIZE}px; }}

/* 输入与列表：白表面、细描边、focus 高亮描边（无布局跳动） */
QTableView,QListWidget,QTreeWidget,QPlainTextEdit,QLineEdit,QComboBox,QSpinBox {{
    background:{SURFACE};alternate-background-color:{SURFACE_ALT};
    selection-background-color:{ACCENT_SOFT};selection-color:{TEXT};
    border:1px solid {BORDER};border-radius:{RADIUS}px;padding:4px 8px; }}
QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus,QSpinBox:focus,QTableView:focus {{
    border-color:{ACCENT}; }}
QLineEdit:disabled,QComboBox:disabled,QSpinBox:disabled {{ color:{FAINT};background:{SURFACE_ALT}; }}

/* 下拉弹出层与列表保持同一表面 */
QComboBox QAbstractItemView {{ background:{SURFACE};border:1px solid {BORDER};
    selection-background-color:{TINT};selection-color:{TEXT}; }}

/* 按钮：全状态覆盖（QSS 生效后脱离原生样式，缺状态会显得半成品） */
QPushButton {{ background:{SURFACE};border:1px solid {BORDER};border-radius:{RADIUS}px;
    padding:6px 14px;color:{TEXT}; }}
QPushButton:hover {{ background:{TINT};border-color:{BORDER_STRONG}; }}
QPushButton:pressed {{ background:{ACCENT_SOFT}; }}
QPushButton:disabled {{ color:{FAINT};background:{SURFACE_ALT};border-color:{BORDER}; }}
QPushButton:focus {{ border-color:{ACCENT}; }}

QPushButton[primary="true"] {{ background:{ACCENT};color:{SURFACE};border-color:{ACCENT};font-weight:600; }}
QPushButton[primary="true"]:hover {{ background:{ACCENT_HOVER};border-color:{ACCENT_HOVER}; }}
QPushButton[primary="true"]:pressed {{ background:{ACCENT_PRESS};border-color:{ACCENT_PRESS}; }}
QPushButton[primary="true"]:disabled {{ background:#bfd1f5;border-color:#bfd1f5;color:{SURFACE}; }}

/* 分区导航：几何稳定（始终保留 2px 底边，选中才着色，避免 1px 跳动） */
QPushButton[section="true"] {{ border-bottom:2px solid transparent;background:{SURFACE_ALT}; }}
QPushButton[section="true"]:hover {{ background:{TINT}; }}
QPushButton[section="true"]:checked {{ background:{TINT};color:{ACCENT_HOVER};
    border-color:{BORDER_STRONG};border-bottom:2px solid {ACCENT};font-weight:600; }}

QToolButton {{ background:{SURFACE};border:1px solid {BORDER};border-radius:{RADIUS}px;padding:5px 10px; }}
QToolButton:hover {{ background:{TINT}; }}

/* 表格：表头分区、网格线、行悬停 */
QHeaderView::section {{ background:{SURFACE_ALT};padding:7px 8px;border:0px;
    border-right:1px solid {BORDER};border-bottom:1px solid {BORDER};color:{MUTED};font-weight:600; }}
QTableView {{ gridline-color:{BORDER}; }}
QTableView::item:hover {{ background:{TINT}; }}
QTableView::item:selected {{ background:{ACCENT_SOFT};color:{TEXT}; }}
QListWidget::item {{ padding:4px 6px;border-radius:4px; }}
QListWidget::item:hover {{ background:{TINT}; }}
QListWidget::item:selected {{ background:{ACCENT_SOFT};color:{TEXT}; }}

/* 页签沿用现有结构（报告页/对话框使用） */
QTabBar::tab {{ padding:8px 18px;background:{SURFACE_ALT};border:1px solid {BORDER};
    border-bottom:2px solid transparent;color:{MUTED}; }}
QTabBar::tab:hover {{ background:{TINT}; }}
QTabBar::tab:selected {{ background:{SURFACE};color:{ACCENT};border-bottom:2px solid {ACCENT};font-weight:600; }}

/* 指标卡 */
QLabel[metric="true"] {{ background:{SURFACE};border:1px solid {BORDER};
    border-radius:{RADIUS}px;padding:10px;font-size:13px; }}

/* 菜单与工具提示：与输入表面一致的浮层 */
QMenuBar {{ background:{BG};color:{TEXT}; }}
QMenuBar::item {{ padding:5px 10px;border-radius:4px; }}
QMenuBar::item:selected {{ background:{TINT}; }}
QMenu {{ background:{SURFACE};border:1px solid {BORDER};border-radius:{RADIUS}px; }}
QMenu::item {{ padding:6px 24px; }}
QMenu::item:selected {{ background:{TINT};color:{TEXT}; }}
QToolTip {{ background:{SURFACE};border:1px solid {BORDER_STRONG};color:{TEXT};padding:4px 8px; }}

/* 细滚动条 */
QScrollBar:vertical {{ background:transparent;width:10px;margin:2px; }}
QScrollBar::handle:vertical {{ background:{BORDER_STRONG};border-radius:4px;min-height:24px; }}
QScrollBar::handle:vertical:hover {{ background:{MUTED}; }}
QScrollBar:horizontal {{ background:transparent;height:10px;margin:2px; }}
QScrollBar::handle:horizontal {{ background:{BORDER_STRONG};border-radius:4px;min-width:24px; }}
QScrollBar::handle:horizontal:hover {{ background:{MUTED}; }}
QScrollBar::add-line,QScrollBar::sub-line {{ width:0;height:0; }}
QScrollBar::add-page,QScrollBar::sub-page {{ background:transparent; }}

/* 状态条与进度 */
QStatusBar {{ background:{SURFACE_ALT};border-top:1px solid {BORDER};color:{MUTED}; }}
QProgressBar {{ background:{SURFACE_ALT};border:1px solid {BORDER};border-radius:{RADIUS}px;
    text-align:center;color:{TEXT}; }}
QProgressBar::chunk {{ background:{ACCENT};border-radius:5px; }}

/* 分隔条与分组 */
QSplitter::handle {{ background:{BORDER}; }}
QSplitter::handle:hover {{ background:{BORDER_STRONG}; }}
QGroupBox {{ background:{SURFACE};border:1px solid {BORDER};border-radius:{RADIUS}px;
    margin-top:10px;padding:8px;font-weight:600; }}
QGroupBox::title {{ subcontrol-origin:margin;left:10px;padding:0 4px;color:{MUTED}; }}
"""

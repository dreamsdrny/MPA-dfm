"""行业DFM工具式叠构剖面：Canvas 比例绘制、图例、层选择与来源详情。

铜层厚度按已知值等比绘制；介质/阻焊厚度未提供时只画等分示意带，数值仍标为未获取，
绝不把示意高度当成实测厚度。缺失铜层用灰底加斜纹，避免与 BRD 设计值混淆。
"""
import tkinter as tk
from tkinter import ttk

from src.application.pcb_inputs import STACKUP_KINDS, stackup_visual

COPPER, FINISH, MASK = STACKUP_KINDS["copper"], STACKUP_KINDS["finish"], STACKUP_KINDS["mask"]
COVERLAY, ADHESIVE, STIFFENER = STACKUP_KINDS["coverlay"], STACKUP_KINDS["adhesive"], STACKUP_KINDS["stiffener"]
from src.ui.theme import COLORS


class StackupView(ttk.Frame):
    def __init__(self, master, on_select=None):
        super().__init__(master, style="Card.TFrame", padding=(6, 4))
        self.on_select = on_select
        self.visual = stackup_visual([])
        self._selected = None
        self._scale = 1.0
        header = ttk.Frame(self, style="Card.TFrame")
        header.pack(fill=tk.X)
        self.summary = tk.StringVar()
        ttk.Label(header, textvariable=self.summary, style="CardTitle.TLabel").pack(side=tk.LEFT)
        zoom = ttk.Frame(header, style="Card.TFrame")
        zoom.pack(side=tk.RIGHT)
        ttk.Button(zoom, text="－", width=3, command=lambda: self._zoom(-1)).pack(side=tk.LEFT)
        ttk.Button(zoom, text="＋", width=3, command=lambda: self._zoom(1)).pack(side=tk.LEFT)
        drawing = ttk.Frame(self, style="Card.TFrame")
        drawing.pack(fill=tk.BOTH, expand=True, pady=(4, 2))
        self.canvas = tk.Canvas(drawing, width=330, height=430, highlightthickness=1, bg=COLORS["card"],
                                highlightbackground=COLORS["border"])
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll = ttk.Scrollbar(drawing, orient=tk.VERTICAL, command=self.canvas.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        horizontal = ttk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.canvas.xview)
        horizontal.pack(fill=tk.X)
        self.canvas.configure(yscrollcommand=scroll.set, xscrollcommand=horizontal.set)
        self.canvas.bind("<Configure>", lambda _event: self.draw())
        self.detail = tk.StringVar(value="点击任一层查看材料、厚度与来源；待确认示意不等于BRD已提取")
        ttk.Label(self, textvariable=self.detail, style="CardHint.TLabel", wraplength=330,
                  justify=tk.LEFT).pack(fill=tk.X)

    def set_data(self, rows, **kwargs):
        self.visual = stackup_visual(rows, **kwargs)
        copper = {band["index"] for band in self.visual["bands"] if band["kind"] == COPPER}
        if self._selected not in copper:
            self._selected = None
        self.summary.set(f"{self.visual['board_type_label']} · 铜层 {self.visual['layer_count']} · 已知铜厚合计 {self.visual['total_copper_um']:g} μm"
                         if self.visual["layer_count"] else self.visual["board_type_label"]+" · 叠构待导入")
        self.detail.set("点击任一层查看材料、厚度与来源；未提供的保护层/介质仅示意，补强只代表注明的局部范围")
        self.canvas.yview_moveto(0)
        self.canvas.xview_moveto(0)
        self.draw()

    def select(self, index):
        self._selected = index
        self.draw()

    def refresh(self):
        """重绘当前剖面；数据变化由 set_data 负责，避免这里重复解析。"""
        self.draw()

    def _zoom(self, direction):
        self._scale = max(.5, min(3.0, self._scale + direction * .25))
        self.draw()

    @staticmethod
    def _colors(band):
        if band["kind"] == COPPER:
            if band["status"] == "missing":
                return COLORS["faint"], COLORS["text"]
            if band["status"] == "confirmed":
                return "#D9822B", "#1F2937"
            return "#5C8AA6", "#FFFFFF"
        if band["kind"] == MASK:
            return "#2E7D4F", "#FFFFFF"
        if band["kind"] == FINISH:
            return "#7A5FA8", "#FFFFFF"
        if band["kind"] == COVERLAY:
            return "#D5A83B", "#1F2937"
        if band["kind"] == ADHESIVE:
            return "#F2DDB1", "#1F2937"
        if band["kind"] == STIFFENER:
            return "#8E9AAE", "#FFFFFF"
        if band.get("material", "").upper() in ("PI", "POLYIMIDE"):
            return "#F6CB71", "#1F2937"
        return COLORS["row_alt"], COLORS["muted"]

    def draw(self):
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 260)
        height = max(canvas.winfo_height(), 260)
        bands = self.visual["bands"]
        if not self.visual["layer_count"]:
            canvas.configure(scrollregion=(0, 0, width, height))
            canvas.create_text(width / 2, height / 2, text="导入 BRD 或叠构 JSON 后显示剖面",
                               fill=COLORS["muted"])
            return
        known = [band["thickness_um"] for band in bands
                 if band["kind"] == COPPER and band["thickness_um"] is not None]
        tallest = max(known or [18])
        heights = []
        for band in bands:
            if band["kind"] == COPPER and band["thickness_um"] is not None:
                heights.append(max(3.0, band["thickness_um"] / tallest * 30))
            elif band["kind"] == COPPER:
                heights.append(18)
            else:
                heights.append(12)
        # 顶部说明 + 底部图例都要留位；最厚铜层不超过 46px，避免大窗口把铜层拉成不真实的厚块。
        top, legend_space = 64, 78
        copper_raw = [raw for band, raw in zip(bands, heights) if band["kind"] == COPPER]
        factor = max(.5, min(max(1, height - top - legend_space) / sum(heights), 46 / max(copper_raw or [1]))) * self._scale
        display_heights = [max(20.0, raw * factor) for raw in heights]
        content_height = max(height, top+sum(display_heights)+2*len(bands)+legend_space)
        canvas.configure(scrollregion=(0, 0, max(width, 700), content_height))
        # 宽结果区布局：左侧层名、中间色带、右侧数值与外/内层，最右画孔跨度符号。
        width = max(width, 700)
        label_x, left, right = 216, 224, width - 195
        value_x, edge_x, drill_base = width - 185, width - 85, width - 40
        canvas.create_text(8, 12, text=self.visual["board_type_label"]+" · "+self.visual["scale_note"], anchor="w", fill=COLORS["muted"])
        header_right = (f"板厚 {self.visual['board_thickness_mm']:g} mm"
                        if self.visual["board_thickness_mm"] is not None else "板厚未获取")
        if self.visual["notes"]:
            header_right += " · " + self.visual["notes"][0]
        canvas.create_text(8, 38, text=header_right, anchor="w", width=width-20,
                           fill=COLORS["warn"] if self.visual["board_thickness_mm"] is None or self.visual["notes"]
                           else COLORS["muted"])
        y = top
        positions = {}
        for band, thickness in zip(bands, display_heights):
            fill, _text = self._colors(band)
            band_right = left+(right-left)*.6 if band["kind"] == STIFFENER else right
            hit = canvas.create_rectangle(left, y, band_right, y + thickness, fill=fill, outline=COLORS["border"],
                                          dash=(4, 2) if band.get("schematic") else (), tags=("layer",))
            value = f"{band['thickness_um']:g} μm" if band["thickness_um"] is not None else "未获取"
            canvas.tag_bind(hit, "<Button-1>", lambda _event, row=band: self._clicked(row))
            if band["kind"] == COPPER:
                value = (f"{band['thickness_um']:g} μm" if band["thickness_um"] is not None else "未获取")
                if band["status"] == "missing":
                    for offset in range(int(left), int(right), 9):
                        canvas.create_line(offset, y + thickness, min(offset + thickness, right - 1), y, fill="#FFFFFF")
                if band["outer"]:
                    canvas.create_rectangle(left - 2, y - 1, right + 2, y + thickness + 1,
                                            outline=COLORS["primary"], width=1)
            label = band["label"]+(" · "+band["material"] if band.get("material") else "")
            if band["kind"] == STIFFENER:
                label += "（局部）"
            canvas.create_text(label_x, y + thickness / 2, text=label, anchor="e", fill=COLORS["text"])
            canvas.create_text(value_x, y + thickness / 2, text=value, anchor="w", fill=COLORS["text"])
            if band["kind"] == COPPER:
                positions[band["index"]] = (y, y + thickness)
                canvas.create_text(edge_x, y + thickness / 2, text="外层" if band["outer"] else "内层",
                                   fill=COLORS["muted"])
            if self._selected is not None and band["kind"] == COPPER and band["index"] == self._selected:
                canvas.create_rectangle(left - 3, y - 3, right + 3, y + thickness + 3,
                                        outline=COLORS["primary"], width=2)
            y += thickness + 2
        labels = []
        for offset_index, drill in enumerate(self.visual["drills"][:3]):
            x = drill_base - offset_index * 16
            color = "#C00000" if drill["kind"] == "PTH" else "#7C3AED"
            span = [positions[i] for i in range(drill["top"], drill["bottom"] + 1) if i in positions]
            if not span:
                continue
            canvas.create_line(x, span[0][0], x, span[-1][1], fill=color, width=2,
                               dash=() if drill["kind"] == "PTH" else (4, 3))
            labels.append(f"{drill['kind']} ×{drill['spans']}")
        if labels:
            canvas.create_text(drill_base + 6, content_height - legend_space + 14, anchor="e",
                               text="孔跨度 " + " / ".join(labels), fill="#C00000")
            canvas.create_text(drill_base + 6, content_height - legend_space + 30, anchor="e",
                               text="实线 PTH·虚线 NPTH，不表示逐孔位置", fill=COLORS["faint"])
        x = 6
        legend = [("BRD铜", "#5C8AA6"), ("确认铜", "#D9822B"), ("未获取", COLORS["faint"])]
        present = {band["kind"] for band in bands}
        legend += [(label, color) for kind, label, color in ((MASK,"阻焊","#2E7D4F"),(COVERLAY,"覆盖膜","#D5A83B"),
                   (ADHESIVE,"胶层","#F2DDB1"),(STIFFENER,"局部补强","#8E9AAE"),(FINISH,"表面处理","#7A5FA8")) if kind in present]
        for label, color in legend:
            canvas.create_rectangle(x, content_height - 18, x + 9, content_height - 9, fill=color, outline=COLORS["border"])
            canvas.create_text(x + 12, content_height - 13, text=label, anchor="w", fill=COLORS["muted"])
            x += 78

    def _clicked(self, band):
        if band["kind"] == COPPER:
            self._selected = band["index"]
        self.detail.set(f"{band['label']} · "
                         + (f"{band['thickness_um']:g}μm" if band["thickness_um"] is not None else "厚度未获取")
                         + (f" · {'外层' if band['outer'] else '内层'}" if band["kind"] == COPPER else " · 材料："+(band.get("material") or "未获取"))
                         + f" · {band['source']}"+(" · 范围："+band["scope"] if band.get("scope") else "")
                         + (" · 仅待确认示意" if band.get("schematic") else ""))
        self.draw()
        if self.on_select and band["kind"] == COPPER:
            self.on_select(band)

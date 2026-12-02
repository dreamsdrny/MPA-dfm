"""在 Allegro 中打开实际的 BRD 文件，并通过数字信箱（numeric mailbox）更新其视图。
使用了 Allegro 官方文档中记载的 `-s`、`axlUIWTimerAdd`、`axlMKSConvert` 和 `axlZoomPoints` 功能。
此过程不涉及键盘输入模拟、命令求值、设计编辑或保存操作。.
"""
import math
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from src.allegro_skill import _short_path

BRIDGE_SKILL = r'''; Evan cross-probe: numeric millimeter coordinates only.
evan_dfm_timer = nil
evan_dfm_seq = -1
evan_dfm_design = nil
evan_dfm_request = nil
evan_dfm_ack = nil

procedure(evan_dfm_reply(seq state)
  let((fp)
    fp = outfile(evan_dfm_ack "w")
    when(fp
      fprintf(fp "%d %s\n" seq state)
      close(fp))))

procedure(evan_dfm_tick(window timer elapsed)
  prog((fp data seq x y r answer unit)
    when(axlCurrentDesign() != evan_dfm_design
      evan_dfm_reply(evan_dfm_seq "BOARD_CHANGED")
      return(nil))
    fp = infile(evan_dfm_request)
    unless(fp return(nil))
    data = errset(lineread(fp) nil)
    close(fp)
    unless(data return(nil))
    data = car(data)
    unless(length(data) == 4 return(nil))
    seq = car(data)
    unless(numberp(seq) && seq > evan_dfm_seq return(nil))
    evan_dfm_seq = seq
    unless(numberp(cadr(data)) && numberp(caddr(data)) && numberp(cadddr(data))
      evan_dfm_reply(seq "BAD_COORDINATE")
      return(nil))
    unit = car(axlDBGetDesignUnits())
    x = axlMKSConvert(cadr(data) "millimeters" unit)
    y = axlMKSConvert(caddr(data) "millimeters" unit)
    r = axlMKSConvert(cadddr(data) "millimeters" unit)
    answer = errset(axlZoomPoints(0 list(x-r y+r) list(x+r y-r)) nil)
    if(answer && car(answer)
      then evan_dfm_reply(seq "LOCATED")
      else evan_dfm_reply(seq "ZOOM_FAILED"))))

procedure(evan_dfm_connect(request ack)
  when(evan_dfm_timer axlUIWTimerRemove(evan_dfm_timer))
  evan_dfm_request = request
  evan_dfm_ack = ack
  evan_dfm_design = axlCurrentDesign()
  evan_dfm_seq = -1
  evan_dfm_timer = axlUIWTimerAdd(nil 300 nil 'evan_dfm_tick)
  if(evan_dfm_timer
    then
      evan_dfm_reply(0 "READY")
      evan_dfm_tick(nil nil 0)
    else evan_dfm_reply(0 "TIMER_FAILED")))
'''

def discover_editor(configured=""):
    """按“配置路径 → PATH → Cadence 环境变量 → 标准安装目录”的顺序发现编辑器。"""
    # 第一步：优先使用用户显式配置的路径
    if configured:
        # 去掉首尾空白和可能粘进来的双引号，并展开 ~ 为用户主目录
        path = Path(configured.strip().strip('"')).expanduser()
        # 只有路径确实是文件、且文件名是合法的编辑器可执行文件时才采用
        if path.is_file() and path.name.lower() in ("allegro.exe", "orcadpcb.exe"):
            return str(path.resolve())   # 返回绝对路径
        # 注意：配置失效时不直接返回，继续往下自动发现。
        # 这样即使偏好设置里残留了已卸载的安装路径，也不会掩盖本机真实可用的安装。
        # （A removed installation in preferences must not hide a valid installation.）

    # 第二步：从系统 PATH 环境变量中查找
    candidates = [shutil.which("allegro.exe"), shutil.which("orcadpcb.exe")]

    # 第三步：从 Cadence 相关的环境变量推断安装位置
    # 这些变量通常指向 Cadence 安装根目录，可执行文件位于其下的 tools/bin
    for key in ("CDSROOT", "ALLEGRO_HOME", "CDS_INST_DIR"):
        base = os.environ.get(key)
        if base:
            candidates.extend(str(Path(base) / "tools" / "bin" / name)
                              for name in ("allegro.exe", "orcadpcb.exe"))

    # 第四步：扫描常见的标准安装目录
    # 每个安装一般位于 <根目录>/<版本号>/tools/bin/allegro.exe（如 C:/Cadence/17.4/...）
    for base in (Path("C:/Cadence"), Path("D:/Cadence"),
                 Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Cadence"):
        if base.is_dir():
            # reverse=True 让版本号从高到低排序，从而优先选中最新的安装
            candidates.extend(str(p) for p in sorted(base.glob("*/tools/bin/allegro.exe"), reverse=True))

    # 最后：在全部候选中挑出第一个真实存在的文件并解析为绝对路径；
    # 过滤掉 None（shutil.which 未找到时返回 None）和不存在的路径；
    # 若一个都没有找到，返回空字符串表示“未发现编辑器”。
    return next((str(Path(p).resolve()) for p in candidates if p and Path(p).is_file()), "")


def point_mm(point):
    try:
        x, y = float(point["x_mm"]), float(point["y_mm"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("该项目没有可定位的 X/Y，请先补充对象坐标后重新分析") from None
    if not all(math.isfinite(v) for v in (x, y)):
        raise ValueError("问题坐标不是有限数值")
    return x, y


class AllegroSession:
    """One editor process and one private bridge per BRD. Closing GUI leaves CAD open."""

    def __init__(self, brd_path, editor_path, bridge_dir=None):
        self.brd_path = str(Path(brd_path).resolve())
        self.editor_path = str(Path(editor_path).resolve())
        if not Path(self.brd_path).is_file():
            raise ValueError("BRD 文件不存在：" + self.brd_path)
        if not Path(self.editor_path).is_file():
            raise ValueError("请选择有效的 Allegro PCB Editor 程序")
        self.folder = (Path(bridge_dir) if bridge_dir else Path(tempfile.mkdtemp(prefix="evan-crossprobe-"))).resolve()
        self.folder.mkdir(parents=True, exist_ok=True)
        self.request = self.folder / "point.dat"
        self.ack = self.folder / "point.ack"
        self.script = self.folder / "start.scr"
        self.sequence = 0
        self.process = None
        self.export_dir = ""
        self.request_time = 0.0
        self.source_signature = None

    def prepare(self, export_dir=""):
        # """准备一次与 Allegro 会话交互所需的 Skill 脚本。.
        for stale in (self.ack, self.request):
            stale.unlink(missing_ok=True)
        il = self.folder / "evan_crossprobe.il"
        il.write_text(BRIDGE_SKILL, encoding="ascii")
        skill_path = _short_path(str(il).replace("\\", "/"))
        request = _short_path(str(self.folder).replace("\\", "/")) + "/point.dat"
        ack = _short_path(str(self.folder).replace("\\", "/")) + "/point.ack"
        lines = [f'skill load("{skill_path}")']
        if export_dir:
        # --- 带导出的分支 ---
        # 先把 DFM 数据 bundle 写到 export_dir（包含导出脚本和几何脚本），
        # 并把最终绝对路径记到 self.export_dir。
            from src.allegro_skill import write_bundle
            paths = write_bundle(export_dir)
            self.export_dir = str(Path(export_dir).resolve())
            export_il = _short_path(paths["il"].replace("\\", "/"))
            output = _short_path(self.export_dir.replace("\\", "/"))
            geometry_il = _short_path(paths["geometry_il"].replace("\\", "/"))
            # 关键顺序说明：
            # 必须先完成 CSV 导出，再发出 READY（connect），
            # 否则 GUI 端可能读到上一轮/未写完的 CSV 做出错误分析。
            # 整段用 errset(...) 包裹做错误捕获；errset 返回列表，真值为“无异常”。
            #   1) load 导出脚本
            #   2) evan_pick_all(output)    导出 pick/place 类数据
            #   3) load 几何脚本
            #   4) evan_geometry_all(output) 导出几何数据
            #   5) t                         整段成功标记
            # 成功后：evan_dfm_connect(request ack) 发出 READY 并开始握手
            # 失败时：evan_dfm_reply(0 "EXPORT_FAILED") 直接回报失败
            lines += [f'skill evan_dfm_ack = "{ack}"',
                      (f'skill if(errset(progn(load("{export_il}") evan_pick_all("{output}") '
                      f'load("{geometry_il}") evan_geometry_all("{output}") t) t) '
                      f'then evan_dfm_connect("{request}" "{ack}") '
                      'else evan_dfm_reply(0 "EXPORT_FAILED"))')]
        else:
            lines += [f'skill evan_dfm_connect("{request}" "{ack}")']
        encoding = "mbcs" if os.name == "nt" else "utf-8"
        self.script.write_text("\n".join(lines) + "\n", encoding=encoding, errors="strict")
        return self.script

    def launch(self):
        script = _short_path(str(self.script).replace("\\", "/"))
        # A read-only inspection session leaves the source BRD unchanged.
        with (self.folder / "launch.log").open("wb") as log:
            self.process = subprocess.Popen([self.editor_path, "-readonly", "-s", script,
                                             "-p", str(self.folder), self.brd_path],
                                            cwd=str(self.folder), stdout=log, stderr=subprocess.STDOUT)
        return self.process.pid

    def validate_export(self):
        """校验导出结果是否完整可用, # 导出目录来自 prepare() 中 write_bundle 后记录的绝对路径。"""
        folder = Path(self.export_dir) 
        if not self.export_dir:
            raise ValueError("当前 PCB Editor 会话没有坐标导出目录")
        log = (folder / "evan_pick.log").read_text(encoding="utf-8", errors="replace")
        if "ERROR:" in log or "DONE:" not in log:
            raise ValueError("PCB Editor 坐标导出不完整，请检查：" + str(folder / "evan_pick.log"))
        for name in ("evan_components.csv", "evan_holes.csv", "evan_pads.csv", "evan_traces.csv"):
            with (folder / name).open(encoding="utf-8", errors="replace") as handle:
                if not handle.readline().startswith("UNITS,") or not handle.readline().strip():
                    raise ValueError("PCB Editor 坐标文件缺少单位或表头：" + name)
        return self.export_dir

    def locate(self, point, radius_mm=2.5):
        x, y = point_mm(point)
        # 半径同样做校验：必须能转成 float 且为有限正数。
        # radius <= 0 会让 Allegro 端的视图缩放失去意义，因此提前拦截。
        radius = float(radius_mm)
        if not math.isfinite(radius) or radius <= 0:
            raise ValueError("定位视图半径必须大于 0")
        self.sequence += 1
        temporary = self.folder / "point.tmp"
        temporary.write_text(f"{self.sequence} {x:.9f} {y:.9f} {radius:.9f}\n", encoding="ascii")
        os.replace(temporary, self.request)
        self.request_time = time.monotonic()
        return self.sequence

    def status(self):
        try:
            text = self.ack.read_text(encoding="ascii").split()
            return int(text[0]), text[1]
        except (OSError, ValueError, IndexError):
            # OSError  ：ack 文件不存在（尚未应答）或读取失败
            # ValueError：text[0] 不是合法整数（内容损坏/半截）
            # IndexError：字段不足两个（空文件或只有序号）
            return None, "WAITING"

    # process 为 none 未有进程，process.poll 子进程仍在运行 ，poll() 只查看状态、立即返回。适合轮询循环里反复调用，不会卡住。
    # wait 函数会堵塞 进程 
    def running(self):
        return self.process is not None and self.process.poll() is None


def arrange_editor(pid, app_hwnd):
    """Arrange only the launched editor process and this workbench side by side."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.BOOL]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def collect(hwnd, _):
        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
        if process_id.value == pid and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            if "allegro" in title.value.lower() or "orcad" in title.value.lower():
                windows.append(hwnd)
        return True

    user32.EnumWindows(collect, 0)
    if not windows:
        return False
    rect = wintypes.RECT()
    if not user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
        return False
    width, height = rect.right - rect.left, rect.bottom - rect.top
    app = user32.GetAncestor(app_hwnd, 2) or app_hwnd
    for hwnd, left, size in ((app, rect.left, width // 2),
                             (windows[0], rect.left + width // 2, width - width // 2)):
        user32.ShowWindow(hwnd, 9)
        user32.MoveWindow(hwnd, left, rect.top, size, height, True)
    return True

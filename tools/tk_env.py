"""本机 Tcl/Tk 资源偶发不可用的识别：只用于跳过 GUI 用例，不掩盖真实缺陷。"""

MARKERS = ("can't find a usable init.tcl", "can't find a usable tk.tcl", "tcl_findlibrary",
           "tk wasn't installed properly", "couldn't read file")


def tk_unavailable(message) -> bool:
    text = str(message or "").lower()
    return any(marker in text for marker in MARKERS)

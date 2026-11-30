"""Run the built R20 EXE's licensed top-workspace and R19 hole-process acceptance."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from tools.verify_release import visible_windows
from tools.capture_gerber_ui import capture


def main():
    from src.ui.theme import enable_dpi_awareness
    enable_dpi_awareness()  # capture physical pixels, not a DPI-scaled crop
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    folder = args.evidence.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    release = args.release.resolve()
    metadata = json.loads((release / "release.json").read_text(encoding="utf-8"))
    exe_name = metadata.get("executable", "Evan_MPA_DFM.exe")
    if Path(exe_name).name != exe_name:
        raise ValueError("release executable must be a filename")
    exe = release / exe_name
    env = dict(os.environ, APPDATA=str(folder / "isolated-profile"))
    outcomes = []
    for flag, name in (("--check-top-ui", "top_ui"),
                       ("--check-templates", "templates"),
                       ("--check-hole-process", "holes"),
                       ("--check-deployment", "deployment")):
        output = folder / (name + ".json")
        process = subprocess.run([str(exe), flag, str(output)], cwd=exe.parent, env=env, timeout=180)
        result = json.loads(output.read_text(encoding="utf-8"))
        assert process.returncode == 0 and result.get("valid"), result
        outcomes.append(dict(check=name, returncode=process.returncode, result=result))
    user = ctypes.windll.user32
    user.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    process = subprocess.Popen([str(exe)], cwd=exe.parent, env=env)
    try:
        deadline = time.monotonic() + 70
        handle = None
        while time.monotonic() < deadline:
            windows = visible_windows(process.pid)
            handle = next((hwnd for hwnd, title in windows if "PCB / SMT" in title), None)
            if handle:
                break
            if process.poll() is not None:
                break
            time.sleep(.2)
        assert handle, "R20 packaged main window did not open"
        time.sleep(1)  # bounded settling of native controls before capture, no worker polling
        rect = wintypes.RECT()
        user.GetClientRect(handle, ctypes.byref(rect))

        class Window:
            def winfo_id(self):
                return handle

            def winfo_width(self):
                return rect.right - rect.left

            def winfo_height(self):
                return rect.bottom - rect.top

        bmp = folder / "packaged_white.bmp"
        capture(Window(), bmp)
        with Image.open(bmp) as image:
            image.save(folder / "packaged_white.png")
            pixels = list(image.convert("RGB").resize((100, 70)).getdata())
            white = sum(min(rgb) > 220 for rgb in pixels) / len(pixels)
        assert white > .5, f"Expected white top workspace, white pixel ratio={white}"
        user.PostMessageW(handle, 0x0010, 0, 0)
        process.wait(timeout=30)
        assert process.returncode == 0
        outcomes.append(dict(check="actual_packaged_white_gui", white_pixel_ratio=white,
                             returncode=0))
    finally:
        if process.poll() is None:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True, check=False)
    (folder / "r20_verification.json").write_text(
        json.dumps(outcomes, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps([dict(check=r["check"], returncode=r["returncode"]) for r in outcomes],
                     ensure_ascii=False))


if __name__ == "__main__":
    main()

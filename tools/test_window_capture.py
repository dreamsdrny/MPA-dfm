"""Diagnostic screenshots must render our own HWND, never overlapping apps."""
import os
from unittest.mock import patch

import pytest

from src.infrastructure.window_capture import capture_owned_window


@pytest.mark.skipif(os.name != "nt", reason="Windows HWND rendering")
def test_owned_window_capture_ignores_occluding_window():
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(str(exc))
    try:
        root.geometry("300x200+0+0")
        root.configure(bg="#cc2233")
        root.update()
        overlay = tk.Toplevel(root)
        overlay.geometry("300x200+0+0")
        overlay.configure(bg="#2233cc")
        overlay.lift()
        root.update()
        # Capture the covered red window, not the blue foreground window.
        image = capture_owned_window(root.winfo_id())
        r, g, b = image.convert("RGB").getpixel((image.width//2, image.height//2))
        assert r > 150 and b < 100 and g < 100
        with patch("PIL.ImageGrab.grab", side_effect=OSError("window capture unavailable")) as grab:
            with pytest.raises(OSError, match="window capture unavailable"):
                capture_owned_window(root.winfo_id())
            assert grab.call_count == 1
            assert set(grab.call_args.kwargs) == {"window"}
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows HWND rendering")
def test_invalid_window_rejected_without_any_screenshot():
    with patch("PIL.ImageGrab.grab") as grab:
        with pytest.raises(ValueError, match="当前程序"):
            capture_owned_window(0)
        grab.assert_not_called()

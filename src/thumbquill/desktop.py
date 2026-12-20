import asyncio
import json
import os
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class Window:
    id: int
    app_id: str
    pid: int | None

    @classmethod
    def from_niri(cls, data):
        if data and isinstance(data.get("id"), int):
            return cls(data["id"], data.get("app_id") or "", data.get("pid"))
        return None


class FocusGuard:
    def __init__(self):
        self.window = None
        self.writer = None
        self.monitor = None

    async def start(self):
        try:
            async with asyncio.timeout(1):
                reader, self.writer = await asyncio.open_unix_connection(
                    os.environ["NIRI_SOCKET"], limit=8 * 1024 * 1024,
                )
                self.writer.write(b'"EventStream"\n')
                await self.writer.drain()
                if "Ok" not in json.loads(await reader.readline()):
                    raise ValueError("Could not subscribe to niri.")
                while line := await reader.readline():
                    event = json.loads(line)
                    if "WindowsChanged" in event:
                        windows = event["WindowsChanged"]["windows"]
                        self.window = Window.from_niri(next((w for w in windows if w["is_focused"]), None))
                        break
            if self.window:
                self.monitor = asyncio.create_task(self.watch(reader))
            else:
                self.close()
        except (KeyError, OSError, ValueError):
            self.close()

    async def watch(self, reader):
        try:
            while line := await reader.readline():
                event = json.loads(line)
                if "WindowFocusChanged" in event and event["WindowFocusChanged"]["id"] != self.window.id:
                    break
                if "WindowClosed" in event and event["WindowClosed"]["id"] == self.window.id:
                    break
        except (KeyError, OSError, ValueError):
            pass
        finally:
            self.window = None
            self.writer.close()

    def close(self):
        if self.monitor:
            self.monitor.cancel()
        if self.writer:
            self.writer.close()
        self.window = None


TERMINALS = {
    "alacritty", "com.gexperts.tilix", "com.mitchellh.ghostty", "contour",
    "deepin-terminal", "foot", "footclient", "ghostty", "gnome-terminal-server",
    "io.elementary.terminal", "kgx", "kitty", "konsole", "lxterminal",
    "org.gnome.console", "org.gnome.ptyxis", "org.gnome.terminal", "org.kde.konsole",
    "org.wezfurlong.wezterm", "rio", "rxvt", "st", "terminator", "tilix", "urxvt",
    "wayst", "xfce4-terminal", "xterm",
}


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=2).strip()


def focused_window() -> Window | None:
    try:
        return Window.from_niri(json.loads(output("niri", "msg", "-j", "focused-window")))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def copy_text(text: str) -> None:
    subprocess.run(
        ["wl-copy", "--type", "text/plain;charset=utf-8"], input=text.encode(),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=3,
    )


def paste(focus: FocusGuard, text: str) -> bool:
    target = focus.window
    if target is None or focused_window() != target:
        return False
    copy_text(text)
    if target.app_id == "Chatgpt":
        xid = output("xdotool", "getactivewindow")
        if not output("xprop", "-id", xid, "WM_CLASS").endswith(', "Chatgpt"'):
            return False
        keys = ["xdotool", "key", "ctrl+v"]
    else:
        keys = ["dms", "clipboard", "send-paste"]
        if target.app_id.lower() in TERMINALS:
            keys.append("--shift")
    if focused_window() != target or focus.window != target:
        return False
    subprocess.run(keys, check=True, timeout=2)
    return True

"""Thin wrapper around the Android Debug Bridge (adb) command-line tool."""

import glob
import os
import re
import shutil
import subprocess
import time


class AdbError(RuntimeError):
    pass


def find_adb() -> str | None:
    found = shutil.which("adb")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        os.path.join(local, "Microsoft", "WinGet", "Links", "adb.exe"),
        os.path.join(local, "Android", "Sdk", "platform-tools", "adb.exe"),
        r"C:\platform-tools\adb.exe",
    ]
    candidates += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "*PlatformTools*", "**", "adb.exe"), recursive=True)
    candidates += glob.glob(os.path.join(local, "Microsoft", "WinGet", "Packages", "*scrcpy*", "**", "adb.exe"), recursive=True)
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


class Adb:
    def __init__(self, serial: str | None = None):
        self.adb = find_adb()
        if not self.adb:
            raise AdbError(
                "adb was not found. Install it with:  winget install Google.PlatformTools  "
                "(or install scrcpy, which bundles adb), then open a new terminal."
            )
        self.serial = None
        self.serial = serial or self._pick_device()
        self._size = None

    # ---- low level -------------------------------------------------------
    def _cmd(self, args):
        base = [self.adb]
        if self.serial:
            base += ["-s", self.serial]
        return base + list(args)

    def run(self, *args, timeout=60, check=True) -> str:
        p = subprocess.run(self._cmd(args), capture_output=True, timeout=timeout)
        out = p.stdout.decode("utf-8", "replace")
        if check and p.returncode != 0:
            err = p.stderr.decode("utf-8", "replace").strip() or out.strip()
            raise AdbError(f"adb {' '.join(args)} failed: {err}")
        return out

    def run_bytes(self, *args, timeout=60) -> bytes:
        p = subprocess.run(self._cmd(args), capture_output=True, timeout=timeout)
        if p.returncode != 0:
            raise AdbError(f"adb {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
        return p.stdout

    def shell(self, command: str, timeout=60, check=True) -> str:
        return self.run("shell", command, timeout=timeout, check=check)

    # ---- device ----------------------------------------------------------
    def _pick_device(self) -> str:
        out = subprocess.run([self.adb, "devices"], capture_output=True, timeout=30).stdout.decode("utf-8", "replace")
        ready, other = [], []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                (ready if parts[1] == "device" else other).append(f"{parts[0]} ({parts[1]})")
        if ready:
            return ready[0].split(" ")[0]
        if other:
            raise AdbError(
                "Phone found but not ready: " + ", ".join(other)
                + ". If it says 'unauthorized', unlock the phone and tap 'Allow USB debugging'."
            )
        raise AdbError(
            "No Android phone connected. Plug it in by USB with USB debugging on "
            "(or pair over Wi-Fi with 'adb pair' / 'adb connect'), then run 'adb devices'."
        )

    def screen_size(self) -> tuple[int, int]:
        if not self._size:
            out = self.shell("wm size")
            m = re.findall(r"(\d+)x(\d+)", out)
            if not m:
                raise AdbError(f"Could not read screen size: {out!r}")
            w, h = map(int, m[-1])  # last = override size if present
            self._size = (w, h)
        return self._size

    def wake_and_check_unlocked(self) -> bool:
        self.shell("input keyevent KEYCODE_WAKEUP", check=False)
        time.sleep(1)
        out = self.shell("dumpsys window", check=False, timeout=30)
        locked = re.search(r"mDreamingLockscreen=true|isStatusBarKeyguard=true|mShowingLockscreen=true", out)
        return not locked

    def list_packages(self) -> list[str]:
        out = self.shell("pm list packages")
        return [l.split(":", 1)[1].strip() for l in out.splitlines() if l.startswith("package:")]

    def find_package(self, hints: list[str]) -> str | None:
        # Only accept packages that look like the TV app, never the Kuku FM audio app.
        pkgs = self.list_packages()
        for hint in hints:
            tv = [p for p in pkgs if hint.lower() in p.lower() and "tv" in p.lower()]
            if tv:
                return tv[0]
        return None

    def candidate_packages(self, hints: list[str]) -> list[str]:
        pkgs = self.list_packages()
        return sorted({p for p in pkgs for h in hints if h.lower() in p.lower()})

    def launch(self, package: str):
        self.shell(f"monkey -p {package} -c android.intent.category.LAUNCHER 1", check=False)

    def force_stop(self, package: str):
        self.shell(f"am force-stop {package}", check=False)

    def current_package(self) -> str:
        out = self.shell("dumpsys window", check=False, timeout=30)
        m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)/", out) or re.search(r"mFocusedApp=.*? ([\w.]+)/", out)
        return m.group(1) if m else ""

    # ---- UI --------------------------------------------------------------
    def dump_ui(self, retries: int = 3) -> str:
        last = ""
        for attempt in range(retries):
            try:
                self.shell("uiautomator dump /sdcard/kuku_ui.xml", timeout=40, check=False)
                xml = self.run("exec-out", "cat", "/sdcard/kuku_ui.xml", timeout=30)
                if "<hierarchy" in xml:
                    return xml[xml.index("<?xml") if "<?xml" in xml else xml.index("<hierarchy"):]
                last = xml
            except subprocess.TimeoutExpired:
                last = "timeout"
            time.sleep(1.5 * (attempt + 1))
        raise AdbError(
            f"uiautomator dump failed ({last[:200]!r}). Autoplaying video can block it: "
            "pause the video or turn off autoplay in the app and try again."
        )

    def screenshot(self, path: str):
        data = self.run_bytes("exec-out", "screencap", "-p", timeout=30)
        with open(path, "wb") as f:
            f.write(data)

    def tap(self, x: int, y: int):
        self.shell(f"input tap {int(x)} {int(y)}")

    def swipe(self, x1, y1, x2, y2, ms: int = 450):
        self.shell(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {ms}")

    def scroll_down(self):
        w, h = self.screen_size()
        self.swipe(w // 2, int(h * 0.75), w // 2, int(h * 0.30), 500)

    def back(self):
        self.shell("input keyevent KEYCODE_BACK")

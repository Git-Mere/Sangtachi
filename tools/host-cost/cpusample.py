"""호스트 프로세스의 CPU 시간을 1초마다 적는다 (ADR 0044). Windows 전용. 표준 라이브러리만 쓴다.

    python tools/host-cost/cpusample.py --pid PID --out cpu.csv

줄마다 `epoch초,누적CPU초` 다. 누적 CPU 는 사용자와 커널 시간의 합이다(GetProcessTimes).
프로세스가 끝나면 멈춘다.
"""

import argparse
import ctypes
import sys
import time
from ctypes import wintypes

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
INTERVAL_S = 1.0

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]


def _seconds(ft):
    return ((ft.dwHighDateTime << 32) | ft.dwLowDateTime) / 1e7  # 100ns 단위


def cpu_seconds(handle):
    c, e, k, u = (wintypes.FILETIME() for _ in range(4))
    if not kernel32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
        raise ctypes.WinError(ctypes.get_last_error())
    return _seconds(k) + _seconds(u)


def alive(handle):
    code = wintypes.DWORD()
    if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
        raise ctypes.WinError(ctypes.get_last_error())
    return code.value == STILL_ACTIVE


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, a.pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    with open(a.out, "w", encoding="utf-8", newline="\n") as f:
        f.write("epoch_s,cpu_s\n")
        next_t = time.monotonic()
        while alive(handle):
            f.write(f"{time.time():.3f},{cpu_seconds(handle):.4f}\n")
            f.flush()
            next_t += INTERVAL_S
            time.sleep(max(0.0, next_t - time.monotonic()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

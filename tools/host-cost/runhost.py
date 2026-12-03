"""측정 호스트 실행기 (ADR 0044). 기기 A 에서 상타치 콘솔 호스트를 띄우고 붙어 있는다.

    python tools/host-cost/runhost.py --exe <sangtachi_client.exe> --server <IPv4:포트> --server-pin <고정값> --out <폴더> [--no-adapter]

- 호스트 표준 오류의 줄마다 앞에 epoch 초를 붙여 `<폴더>/host.log` 에 쓴다 (hostcost.py 의 입력)
- 방 코드를 `<폴더>/room` 에 쓴다
- `admission.request` 를 보면 `approve <이름>` 을 보낸다. 모든 참가에 호스트의 수락이 필요하다 (ADR 0043)
- 호스트 프로세스의 CPU 시간을 1초마다 `<폴더>/cpu.csv` 에 쓴다 (cpusample.py)
- 이 프로세스의 표준 입력 한 줄은 호스트에 그대로 넘긴다. EOF 나 Ctrl+C 면 호스트에 `quit` 를 보내고 끝난다
"""

import argparse
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cpusample  # noqa: E402

ADMISSION = re.compile(r"admission\.request peer_id=\d+ name=(\S+)")
ROOM = re.compile(r"^ROOM ([A-Z0-9]{6})\s*$")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--exe", required=True)
    ap.add_argument("--server", required=True)
    ap.add_argument("--server-pin", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--name", default="hc_host")
    ap.add_argument("--no-adapter", action="store_true")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    args = [a.exe, "host", "--server", a.server, "--server-pin", a.server_pin, "--name", a.name]
    if a.no_adapter:
        args.append("--no-adapter")
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            cwd=Path(a.exe).parent)
    lock = threading.Lock()

    def send(line):
        with lock:
            try:
                proc.stdin.write((line + "\n").encode())
                proc.stdin.flush()
            except OSError:
                pass

    def pump_err():
        with open(a.out / "host.log", "w", encoding="utf-8", newline="\n") as log:
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                log.write(f"{time.time():.3f} {line}\n")
                log.flush()
                m = ADMISSION.search(line)
                if m:
                    send(f"approve {m.group(1)}")

    def pump_out():
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            print(line, flush=True)
            m = ROOM.match(line)
            if m:
                (a.out / "room").write_text(m.group(1) + "\n", encoding="ascii")

    def sample_cpu():
        handle = cpusample.kernel32.OpenProcess(cpusample.PROCESS_QUERY_LIMITED_INFORMATION, False, proc.pid)
        with open(a.out / "cpu.csv", "w", encoding="utf-8", newline="\n") as f:
            f.write("epoch_s,cpu_s\n")
            next_t = time.monotonic()
            while cpusample.alive(handle):
                f.write(f"{time.time():.3f},{cpusample.cpu_seconds(handle):.4f}\n")
                f.flush()
                next_t += cpusample.INTERVAL_S
                time.sleep(max(0.0, next_t - time.monotonic()))

    threads = [threading.Thread(target=t, daemon=True) for t in (pump_err, pump_out, sample_cpu)]
    for t in threads:
        t.start()
    try:
        for line in sys.stdin:
            send(line.rstrip("\r\n"))
    except KeyboardInterrupt:
        pass
    send("quit")
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    for t in threads:
        t.join(5)
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())

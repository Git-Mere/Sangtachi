"""인원 확대 측정 실행기 (ADR 0044). 기기 A 의 관리자 셸에서 돈다. 호스트가 가상 어댑터를 만든다.

    python tools/host-cost/measure.py --exe <측정용 sangtachi_client.exe> --java <java.exe> --mc <Minecraft 서버 폴더>
        --server <A 의 LAN IPv4>:<포트> --server-pin <고정값> --g <ssh 대상> --g-dir <G 의 작업 폴더> --out <폴더> [--n 2 3 ...]

미리 되어 있어야 하는 것. 측정용 제어 서버(cpserve.py)가 떠 있다. G 에서 `netns.sh up` 으로 네임스페이스가 N - 1 개
이상 있다. A 에 192.168.88.0/24 를 G 로 보내는 경로가 있다. Minecraft 서버 폴더에 server.jar 와 eula.txt 가 있다.

N 마다 새 월드(같은 시드)로 서버를 띄우고, 호스트와 플레이어 N - 1 명, 봇 N - 1 개를 붙인 뒤 모인 구간과 흩어진 구간을
5분씩 잰다. 결과는 `<폴더>/host.log`, `<폴더>/cpu.csv`, `<폴더>/windows.txt` 이고 hostcost.py 가 판정한다.
G 에서 txsample.py 가 적은 호스트 업로드는 `<폴더>/upload.csv` 이고 hostupload.py 가 값을 낸다 (ADR 0053).
"""

import argparse
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LADDER = (2, 3, 4, 5, 6, 8, 12, 16)
WINDOW_S = 300
SETTLE_S = 30
SEED = "20261130"
PROPERTIES = f"""online-mode=false
white-list=false
enforce-whitelist=false
server-port=25565
level-name=hc
level-seed={SEED}
spawn-protection=0
max-players=20
"""


def log(msg):
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def ssh(target, command, timeout=120):
    # 표준 입력을 닫는다. 콘솔을 물려받으면 ssh 가 거기서 읽느라 끝나지 않는다.
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", target, command], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"ssh failed ({r.returncode}): {command}\n{r.stdout}{r.stderr}")
    return r.stdout


def wait_for(predicate, timeout_s, what):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(1)
    raise TimeoutError(what)


def start_minecraft(java, folder):
    shutil.rmtree(folder / "hc", ignore_errors=True)
    (folder / "server.properties").write_text(PROPERTIES, encoding="ascii")
    out = open(folder / "server.out", "w", encoding="utf-8")
    proc = subprocess.Popen([java, "-Xms2G", "-Xmx4G", "-jar", "server.jar", "nogui"], cwd=folder,
                            stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, text=True)
    try:
        wait_for(lambda: "Done (" in (folder / "server.out").read_text(encoding="utf-8", errors="replace"), 180,
                 "minecraft server did not start")
    except BaseException:
        stop_minecraft(proc, out)
        raise
    return proc, out


def stop_minecraft(proc, out):
    try:
        proc.stdin.write("stop\n")
        proc.stdin.flush()
        proc.wait(60)
    except (OSError, subprocess.TimeoutExpired):
        proc.kill()
        proc.wait()
    out.close()


def count(path, pattern):
    try:
        return len(re.findall(pattern, path.read_text(encoding="utf-8", errors="replace"), re.M))
    except FileNotFoundError:
        return 0


def bots_lost(a, gdir, expected):
    """끊겼다고 적은 봇과, 적지 못하고 사라진 봇(살아 있는 node 가 모자란 만큼)."""
    logged = int(ssh(a.g, f"cat {gdir}/bots/b*.log | grep -cE ' (end|kicked) ' || true").strip() or 0)
    alive = int(ssh(a.g, "pgrep -c -f '^node .*/bot\\.js .* hc_b[0-9]+ ' || true").strip() or 0)
    return max(logged, expected - alive)


def run_n(n, a, windows):
    """N 하나를 잰다. 봇이 하나라도 끊긴 구간은 windows 에 적지 않는다. 그 N 은 판정할 수 없게 된다."""
    d = a.out / f"N{n}"
    d.mkdir(parents=True, exist_ok=True)
    gdir = shlex.quote(f"{a.g_dir}/run/N{n}")
    g_dir = shlex.quote(a.g_dir)
    (d / "room").unlink(missing_ok=True)  # 앞 실행의 방 코드로 플레이어를 보내지 않는다
    log(f"N={n}: minecraft")
    mc, mc_out = start_minecraft(a.java, a.mc)
    try:
        host = subprocess.Popen([sys.executable, str(HERE / "runhost.py"), "--exe", a.exe, "--server", a.server,
                                 "--server-pin", a.server_pin, "--out", str(d)],
                                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
        try:
            try:
                wait_for(lambda: (d / "room").exists(), 60, "no room")
                room = (d / "room").read_text().strip()
                wait_for(lambda: count(d / "host.log", r"control\.result op=register_candidate ok=true") >= 1, 60,
                         "host did not register")
                log(f"N={n}: room {room}, players")
                ssh(a.g, f"sudo rm -rf {gdir}; sudo {g_dir}/players.sh start {n - 1} {room} {shlex.quote(a.server)} "
                         f"{shlex.quote(a.server_pin)} "
                         f"{g_dir}/build/client/sangtachi_client {gdir}")
                # 리다이렉트도 root 가 연다. 작업 폴더는 sudo players.sh 가 root 로 만들었다
                sampler = f"setsid python3 {g_dir}/txsample.py --out {gdir}/upload.csv < /dev/null > {gdir}/txsample.err 2>&1 &"
                ssh(a.g, f"sudo bash -c {shlex.quote(sampler)}")
                wait_for(lambda: int(ssh(a.g, f"sudo cat {gdir}/upload.csv 2>/dev/null | wc -l").strip() or 0) >= 3, 15,
                         "upload sampler did not start")  # 머리 줄과 표본 둘
                wait_for(lambda: count(d / "host.log", r"to=CONNECTED") >= n - 1, 120, "players did not connect")
                log(f"N={n}: bots")
                ssh(a.g, f"sudo {g_dir}/bots.sh start {n - 1} 10.100.0.1:25565 {shlex.quote(a.bot_dir)} {gdir}/bots")
                wait_for(lambda: int(ssh(a.g, f"cat {gdir}/bots/b*.log | grep -c ' spawn ' || true").strip() or 0) >= n - 1,
                         180, "bots did not spawn")
                time.sleep(SETTLE_S)
                for kind in ("gather", "roam"):
                    ssh(a.g, f"sudo {g_dir}/bots.sh mode {kind} {gdir}/bots")
                    if kind == "roam":
                        time.sleep(SETTLE_S)
                    start = time.time()
                    log(f"N={n}: {kind} window")
                    time.sleep(a.window_s)
                    end = time.time()
                    lost = bots_lost(a, gdir, n - 1)
                    if lost:
                        windows.write(f"# N={n} {kind} dropped: {lost} bot(s) lost\n")
                    else:
                        windows.write(f"{n} {kind} {start:.3f} {end:.3f}\n")
                    windows.flush()
            finally:
                ssh(a.g, f"sudo {g_dir}/bots.sh stop; sudo {g_dir}/players.sh stop; sudo pkill -f '/txsample\\.py --out' || true")
                upload = ssh(a.g, f"sudo cat {gdir}/upload.csv 2>/dev/null || true")
                (d / "upload.csv").write_text(upload, encoding="utf-8")
                if upload.count("\n") < 3:  # 머리 줄과 표본 둘. 예외를 내면 원래 실패의 이유를 덮으므로 적기만 한다
                    windows.write(f"# N={n} upload not collected\n")
                    windows.flush()
        finally:
            try:
                host.stdin.close()
                host.wait(30)
            except (OSError, subprocess.TimeoutExpired):
                host.kill()
                host.wait()
    finally:
        stop_minecraft(mc, mc_out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--exe", required=True)
    ap.add_argument("--java", required=True)
    ap.add_argument("--mc", required=True, type=Path)
    ap.add_argument("--server", required=True)
    ap.add_argument("--server-pin", required=True, help="cpserve.py 의 시험 인증서면 control-server/tests/tls/pin.txt 의 값")
    ap.add_argument("--g", required=True)
    ap.add_argument("--g-dir", required=True)
    ap.add_argument("--bot-dir", required=True)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--n", type=int, nargs="+", default=list(LADDER))
    ap.add_argument("--window-s", type=int, default=WINDOW_S, help="window length. ADR 0044 is 300; shorter only for a smoke run")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    with open(a.out / "windows.txt", "a", encoding="utf-8", newline="\n") as windows:
        for n in a.n:
            try:
                run_n(n, a, windows)
            except Exception as exc:  # 그 N 은 판정할 수 없다. 다음 N 으로 간다
                log(f"N={n}: FAILED {exc}")
                windows.write(f"# N={n} failed: {type(exc).__name__}: {str(exc).splitlines()[0]}\n")
                windows.flush()
    for name in ("host.log", "cpu.csv", "upload.csv"):
        with open(a.out / name, "w", encoding="utf-8", newline="\n") as dst:
            for n in a.n:
                src = a.out / f"N{n}" / name
                if src.exists():
                    dst.write(src.read_text(encoding="utf-8"))
    log("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())

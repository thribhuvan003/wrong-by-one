"""Isolated Blood candidate. Compare exact JSON results before any timing."""
import json
import os
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time

from evaluation.gate_eval import cases
from feedcheck.gate import run

binary = str(Path(sys.argv[1]).resolve())
python = [sys.executable, "-m", "feedcheck.gate"]
blood = [binary]
rng = random.Random(20270102)


def texts(ids, rows):
    return "id\n" + "\n".join(ids), "id,value\n" + "\n".join(",".join(row) for row in rows)


def write_inputs(folder, a, b):
    expected, received = folder / "expected.csv", folder / "received.csv"
    expected.write_bytes(a.encode("utf-8"))
    received.write_bytes(b.encode("utf-8"))
    return [str(expected), str(received)]


def execute(command, paths, metric):
    result = subprocess.run(command + paths + [metric], capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(f"{command[0]} exited {result.returncode}: {result.stderr.decode(errors='replace')[:1200]}")
    return json.loads(result.stdout)


def parity(folder):
    tested = 0
    for domain, kind, fault, seed, ids, rows, _ in cases():
        a, b = texts(ids, rows)
        expected = run(a, b, kind)
        actual = execute(blood, write_inputs(folder, a, b), kind)
        if actual != expected:
            raise AssertionError(f"Parity failed on {domain}/{fault}/{seed}: expected {expected}, got {actual}")
        tested += 1
    pool = ["a", "", "void", "a-1", "x"*129, "a,b", "☃", " z", "99", "a\r"]
    values = ["0", "1", "2", "00", "-1", "999999999", "1000000000", "", "1,2", "2\r"]
    for seed in range(240):
        a = "id\n" + "\n".join(rng.choices(pool, k=rng.randrange(1, 11)))
        b = "id,value\n" + "\n".join(rng.choice(pool)+","+rng.choice(values) for _ in range(rng.randrange(1, 16)))
        if rng.choice([False,True]):
            a = "\ufeff" + a.replace("\n","\r\n") + "\r\n"
        kind = rng.choice(["rate", "sum"])
        expected = run(a,b,kind)
        actual = execute(blood, write_inputs(folder,a,b),kind)
        if actual != expected:
            raise AssertionError(f"Generated CSV parity failed seed {seed}: expected {expected}, got {actual}")
        tested += 1
    for a, b in [("wrong\na","id,value\na,1"), ("id\n"+"a\n"*50001, "id,value\na,1"),
                 ("id\n"+"x"*2000000,"id,value\na,1")]:
        paths = write_inputs(folder, a, b)
        for command in (python, blood):
            p = subprocess.run(command+paths+["rate"], capture_output=True, timeout=30)
            assert p.returncode == 2, f"Invalid input did not exit 2: {command[0]}: {p.returncode}"
    paths = write_inputs(folder, "id\na\nb", "id,value\na,1")
    expected = run("id\na\nb", "id,value\na,1", "rate")
    for command in (python, blood):
        p = subprocess.run(command+paths+["rate", "--require-complete"], capture_output=True, timeout=30)
        assert p.returncode == 3 and json.loads(p.stdout) == expected
    paths = write_inputs(folder, "id\na", "id,value\na,1")
    for command in (python, blood):
        p = subprocess.run(command+paths+["rate", "--require-complete"], capture_output=True, timeout=30)
        assert p.returncode == 0 and json.loads(p.stdout)["checked_count"] == 1
    Path(paths[1]).write_bytes(b"id,value\n\xff")
    for command in (python, blood):
        p = subprocess.run(command+paths+["rate"], capture_output=True, timeout=30)
        assert p.returncode == 2
    # A native input FIFO must not hang waiting for a writer.
    fifo = folder / "fifo"
    os.mkfifo(fifo)
    p = subprocess.run(blood+[str(fifo),paths[1],"rate"], capture_output=True, timeout=3)
    assert p.returncode == 2
    print(f"Exact full JSON parity: {tested} cases; 3 format/limit checks, malformed UTF-8, blocked/complete exit statuses, and native FIFO refusal.", flush=True)
    return tested


def benchmark(folder):
    ids = [f"R{i:05}" for i in range(50_000)]
    a = "id\n" + "\n".join(ids)
    output = {}
    for workload, rows, metric in [
        ("valid_rate", [[ident,str(i%2)] for i,ident in enumerate(ids)], "rate"),
        ("valid_sum", [[ident,str(i*17)] for i,ident in enumerate(ids)], "sum"),
        ("missing_rate", [[ident,str(i%2)] for i,ident in enumerate(ids[:-1])], "rate"),
    ]:
        _, b = texts(ids, rows)
        paths = write_inputs(folder, a, b)
        expected = run(a,b,metric)
        choices = [("python",python),("blood",blood)]
        for name, command in choices:
            assert execute(command, paths, metric) == expected
        measurements = {name: {"wall_ms": [], "max_rss_kib": []} for name, _ in choices}
        for i in range(11):
            for name, command in (choices if i%2==0 else choices[::-1]):
                start = time.perf_counter()
                p = subprocess.run(["/usr/bin/time","-f","%M",*command,*paths,metric],
                                   capture_output=True,check=True,timeout=30)
                elapsed = (time.perf_counter()-start)*1000
                assert json.loads(p.stdout) == expected
                measurements[name]["wall_ms"].append(round(elapsed,3))
                measurements[name]["max_rss_kib"].append(int(p.stderr.decode().strip().splitlines()[-1]))
        for m in measurements.values():
            m["median_wall_ms"] = statistics.median(m["wall_ms"])
            m["median_max_rss_kib"] = statistics.median(m["max_rss_kib"])
        output[workload] = measurements
    return output


with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    count = parity(folder)
    measurements = {
        "scope": "11 alternating paired fresh processes, identical generated UTF-8 CSV files (50k IDs), matching full JSON outputs. Includes process startup, file reads, parsing, gate and JSON serialization. Linux /usr/bin/time peak RSS, not Python tracemalloc. Blood bounded regular-file reader and --require-complete checked. No receipt hashes measured; native is opt-in experimental.",
        "environment": {"python": sys.version.split()[0], "os": platform.platform(),
                        "blood": "0.0.30", "machine": platform.machine()},
        "parity_cases": count,
        "workloads": benchmark(folder),
    }
    print(json.dumps(measurements, indent=2))
    Path("blood-probe.json").write_text(json.dumps(measurements, indent=2)+"\n",encoding="utf-8")

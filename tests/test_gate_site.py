"""Cross-language parity and evidence checks for the new browser-local gate."""
import json, random, shutil, subprocess, unittest
from pathlib import Path
from evaluation.gate_eval import cases
from feedcheck.gate import check,run
ROOT=Path(__file__).parents[1]
WEB=ROOT/"docs/v2"
class GateSite(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"),"Node required for browser gate parity")
    def test_same_contract_all_cases(self):
        fixtures=[];expected=[]
        for _,kind,fault,seed,ids,rows,_ in cases():
            fixtures.append([ids,rows,kind]);expected.append(check(ids,rows,kind))
        script="const fs=require('node:fs'),g=require(process.argv[1]);const inputs=JSON.parse(fs.readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(inputs.map(x=>g.check(...x))));"
        result=subprocess.run(["node","-e",script,str(WEB/"gate.js")],input=json.dumps(fixtures),text=True,capture_output=True,check=True)
        self.assertEqual(json.loads(result.stdout),expected)
    @unittest.skipUnless(shutil.which("node"),"Node required")
    def test_file_parsing_parity(self):
        fixtures=[["id\na\nb","id,value\na,1\nb,0","rate"],["\ufeffid\r\nx\r\n","id,value\r\nx,2500\r\n","sum"],
                  ["id\na","id,value\na,1,2","rate"],["id\na\na","id,value\na,1","rate"],["id\n","id,value\n","sum"]]
        script="const fs=require('node:fs'),g=require(process.argv[1]);process.stdout.write(JSON.stringify(JSON.parse(fs.readFileSync(0,'utf8')).map(x=>g.run(...x))));"
        result=subprocess.run(["node","-e",script,str(WEB/"gate.js")],input=json.dumps(fixtures),text=True,capture_output=True,check=True)
        self.assertEqual(json.loads(result.stdout),[run(*x) for x in fixtures])
    @unittest.skipUnless(shutil.which("node"),"Node required for browser parity")
    def test_generated_csv_parity(self):
        rng = random.Random(20270102)
        ids = ["a", "b", "c", "a-2", "missing", "", "a,b", "🚫", "x"*129, " space", "z\r"]
        values = ["0", "1", "2", "000", "-1", "999999999", "1000000000", "", "1,0", "2\r"]
        fixtures = []
        for _ in range(240):
            a = "id\n" + "\n".join(rng.choices(ids, k=rng.randrange(1, 11)))
            b = "id,value\n" + "\n".join(rng.choice(ids) + "," + rng.choice(values) for _ in range(rng.randrange(1, 16)))
            if rng.choice([False, True]):
                a = "\ufeff" + a.replace("\n", "\r\n") + "\r\n"
            fixtures.append([a, b, rng.choice(["rate", "sum"])])
        script = """const fs=require('node:fs'),g=require(process.argv[1]);
        console.log(JSON.stringify(JSON.parse(fs.readFileSync(0,'utf8')).map(x=>g.run(...x))));"""
        output = subprocess.run(["node", "-e", script, str(WEB/"gate.js")], input=json.dumps(fixtures),
                                text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(output.stdout), [run(*case) for case in fixtures])

    def test_evidence_gate_and_benchmark(self):
        e=json.loads((ROOT/"evidence/gate-v1.json").read_text())
        table=e["cases_by_kind"]
        self.assertEqual(sum(sum(x["gate"].values()) for x in table.values()),1600)
        self.assertEqual(sum(table[k]["gate"]["withheld"] for k in ("missing","unknown","conflicting","invalid")),800)
        self.assertTrue(all(x["gate"]==x["strict_sql"] for x in table.values()))
        for name in ("gate-v1.json","timestamp-cache.json","timestamp-cache-million.json","blood-gate.json"):
            self.assertEqual((ROOT/"evidence"/name).read_bytes(),(WEB/name).read_bytes())
        home=(WEB/"index.html").read_text()
        engineering=(WEB/"engineers.html").read_text()
        hundred=json.loads((ROOT/"evidence/timestamp-cache.json").read_text())
        million=json.loads((ROOT/"evidence/timestamp-cache-million.json").read_text())
        self.assertIn(f"{hundred['median_seconds']['before']:.2f} → {hundred['median_seconds']['after']:.2f} s",engineering)
        self.assertIn(f"{million['median_seconds']['before']:.1f} s → {million['median_seconds']['after']:.1f} s",engineering)
        limits=json.loads((ROOT/"evidence/gate-optimized.json").read_text())["results"]
        for workload in limits.values():
            for version in ("before","after"):
                self.assertIn(f"{workload[version]['median_peak_mib']:.2f} MiB", engineering)
            self.assertIn(f"{1000*workload['before']['median_seconds']:.2f} → {1000*workload['after']['median_seconds']:.2f} ms",engineering)
        native=json.loads((ROOT/"evidence/blood-gate.json").read_text())
        self.assertEqual(native["parity_cases"],1840)
        for workload in native["workloads"].values():
            py,blood=workload["python"],workload["blood"]
            self.assertEqual(len(py["wall_ms"]),11)
            self.assertEqual(len(blood["wall_ms"]),11)
            self.assertIn(f"{py['median_wall_ms']:.2f} → {blood['median_wall_ms']:.2f} ms",engineering)
            self.assertIn(f"{py['median_max_rss_kib']:,} → {blood['median_max_rss_kib']:,} KiB",engineering)
        rate=native["workloads"]["valid_rate"]
        for version in ("python","blood"):
            self.assertIn(f"{rate[version]['median_wall_ms']:.3f} ms",home)
            self.assertIn(f"{rate[version]['median_max_rss_kib']:,} KiB",home)
        speed=rate["python"]["median_wall_ms"]/rate["blood"]["median_wall_ms"]
        reduction=100*(1-rate["blood"]["median_max_rss_kib"]/rate["python"]["median_max_rss_kib"])
        self.assertIn(f"{speed:.1f}×",home)
        self.assertIn(f"{reduction:.0f}%",home)
        for metric in ("median_wall_ms","median_max_rss_kib"):
            ratio=100*rate["blood"][metric]/rate["python"][metric]
            self.assertIn(f"--bar:{ratio:.2f}%",home)
        self.assertIn("Strict SQL tied",home)
        self.assertNotIn('type="range"',home)

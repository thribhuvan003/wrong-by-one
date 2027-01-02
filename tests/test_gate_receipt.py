"""Contract boundaries and reproducible receipts, independent of the UI."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from feedcheck.gate import LIMIT, parse, receipt, run

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "docs/v2/gate.js"


class ReceiptTests(unittest.TestCase):
    def test_fingerprints_and_blocked_decision(self):
        expected, received = "\ufeffid\r\na\r\nb\r\n", "id,value\r\na,1\r\n"
        first = receipt(expected, received, "rate")
        self.assertEqual(first["contract"], "wbo-gate-v1")
        self.assertEqual(first["decision"], "blocked")
        self.assertEqual(first["sha256"]["expected"], hashlib.sha256(expected.encode()).hexdigest())
        self.assertEqual(first["sha256"]["received"], hashlib.sha256(received.encode()).hexdigest())
        self.assertEqual(first["result"], run(expected, received, "rate"))
        self.assertEqual(first, receipt(expected, received, "rate"))
        completed = receipt(expected, received + "b,0\r\n", "rate")
        self.assertEqual(completed["decision"], "complete")
        self.assertEqual(completed["result"]["checked_sum"], 1)
        self.assertNotEqual(completed["sha256"]["received"], first["sha256"]["received"])

    @unittest.skipUnless(shutil.which("node"), "Node required for receipt parity")
    def test_browser_python_receipt_parity(self):
        cases = [
            ["\ufeffid\r\na\r\nb\r\n", "id,value\r\na,1\r\n", "rate"],
            ["id\na\nb\n", "id,value\na,100\nb,200\nb,200", "sum"],
            ["id\na\nb", "id,value\na,2\nb,1\nb,0", "rate"],
            ["id\na\n🚫", "id,value\na,1", "rate"],
        ]
        script = """const fs=require('node:fs'),g=require(process.argv[1]);
        (async()=>{const input=JSON.parse(fs.readFileSync(0,'utf8'));
        console.log(JSON.stringify(await Promise.all(input.map(x=>g.receipt(...x)))));})().catch(e=>{console.error(e);process.exit(1);});"""
        output = subprocess.run(["node", "-e", script, str(GATE)], input=json.dumps(cases),
                                text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(output.stdout), [receipt(*item) for item in cases])

    def test_row_limit_before_row_allocation(self):
        text = "id\n" + "\n".join(f"R{i}" for i in range(LIMIT))
        self.assertEqual(len(parse(text, "id")), LIMIT)
        self.assertEqual(len(parse(text + "\n", "id")), LIMIT)
        for excess in (text + "\nEXTRA", "id\n" + "\n" * 100_000):
            with self.assertRaisesRegex(ValueError, "50,000"):
                parse(excess, "id")
        with self.assertRaisesRegex(ValueError, "2 MB"):
            parse("id\n" + "x" * 2_000_000, "id")

    @unittest.skipUnless(shutil.which("node"), "Node required for parser parity")
    def test_browser_row_limit_parity(self):
        script = """const fs=require('node:fs'),g=require(process.argv[1]);
        console.log(JSON.stringify(JSON.parse(fs.readFileSync(0,'utf8')).map(s=>{
        try{return g.parse(s,'id').length;}catch(e){return e.message;}})));"""
        cases = ["id\n" + "x\n" * LIMIT, "id\n" + "x\n" * LIMIT + "x",
                 "id\n" + "\n" * 100_000, "id\n" + "x" * 2_000_000]
        output = subprocess.run(["node", "-e", script, str(GATE)], input=json.dumps(cases),
                                text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(output.stdout),
                         [LIMIT, "At most 50,000 rows per file", "At most 50,000 rows per file", "File exceeds 2 MB"])

    def test_cli_receipt_and_invalid_utf8(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / "expected.csv", Path(folder) / "received.csv"
            a.write_bytes(b"\xef\xbb\xbfid\r\na\r\n")
            b.write_bytes(b"id,value\r\na,1\r\n")
            command = [sys.executable, "-m", "feedcheck.gate", str(a), str(b), "rate", "--receipt"]
            output = subprocess.run(command, cwd=ROOT, capture_output=True, check=True)
            self.assertEqual(json.loads(output.stdout), receipt(a.read_bytes().decode(), b.read_bytes().decode(), "rate"))
            self.assertEqual(subprocess.run(command + ["--require-complete"], cwd=ROOT, capture_output=True).returncode, 0)
            b.write_bytes(b"id,value\r\n")
            blocked = subprocess.run(command + ["--require-complete"], cwd=ROOT, capture_output=True)
            self.assertEqual(blocked.returncode, 3)
            self.assertEqual(json.loads(blocked.stdout)["decision"], "blocked")
            plain_blocked = subprocess.run(command[:-1] + ["--require-complete"], cwd=ROOT, capture_output=True)
            self.assertEqual(plain_blocked.returncode, 3)
            self.assertIsNone(json.loads(plain_blocked.stdout)["checked_sum"])
            self.assertEqual(subprocess.run(command, cwd=ROOT, capture_output=True).returncode, 0)
            b.write_bytes(b"id,value\n\xff")
            self.assertNotEqual(subprocess.run(command, cwd=ROOT, capture_output=True).returncode, 0)
            b.write_bytes(b"x" * 2_000_001)
            rejected = subprocess.run(command, cwd=ROOT, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(b"2 MB", rejected.stderr)


if __name__ == "__main__":
    unittest.main()

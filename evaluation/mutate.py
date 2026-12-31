"""Make small mistakes in the program, one at a time. Do the tests notice? python -m evaluation.mutate [output.json]

Rules make every mistake of a few kinds: a comparison turned round, `and` for `or`, a dropped `not`, a number off by one, or a changed
word inside an SQL statement. Some of them change nothing a user could see, so 100% is not the goal. The missed ones are listed.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES, SECONDS = ("importer.py", "report.py", "repair.py", "store.py"), 120
TESTS = [f"tests.test_{name}" for name in ("range", "importer", "report", "repair", "server")]  # the others never run the program
SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.In: ast.NotIn,
        ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.And: ast.Or, ast.Or: ast.And}
SQL = {"NOT EXISTS": "EXISTS", " AND ": " OR ", "!=": "=", "<=": "<", ">=": ">", " IN (": " NOT IN (", "min(": "max(", " > ": " >= "}
IS_SQL = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|WHERE)\b|_at [<>]")


def places(tree):
    """Every possible mistake as (line, what, a function that makes it)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for n, op in enumerate(node.ops):
                yield node.lineno, f"{type(op).__name__} to {SWAP[type(op)].__name__}", lambda node=node, n=n, op=op: node.ops.__setitem__(n, SWAP[type(op)]())
        elif isinstance(node, ast.BoolOp):
            yield node.lineno, f"{type(node.op).__name__} to {SWAP[type(node.op)].__name__}", lambda node=node: setattr(node, "op", SWAP[type(node.op)]())
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yield node.lineno, "not dropped", lambda node=node: setattr(node, "op", ast.UAdd()) or setattr(node, "operand", ast.Call(ast.Name("bool"), [node.operand], []))
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            yield node.lineno, f"{node.value} to {node.value + 1}", lambda node=node: setattr(node, "value", node.value + 1)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and IS_SQL.search(node.value):
            for old, new in SQL.items():
                for found in re.finditer("(?<!IF )" + re.escape(old), node.value):
                    yield node.lineno, f"SQL {old.strip()} to {new.strip()} at {found.start()}", \
                        lambda node=node, a=found.start(), b=found.end(), new=new: setattr(node, "value", node.value[:a] + new + node.value[b:])


def attempt(folder, number, job):
    copy = Path(folder) / str(number)
    for part in ("feedcheck", "tests", "evaluation", "fixtures"):
        shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
    line, what = 0, "nothing changed (control)"
    if job:
        file, index = job
        tree = ast.parse((copy / "feedcheck" / file).read_text("utf-8"))
        line, what, change = list(places(tree))[index]
        change()
        (copy / "feedcheck" / file).write_text(ast.unparse(ast.fix_missing_locations(tree)), "utf-8")
    try:
        result = subprocess.run([sys.executable, "-B", "-m", "unittest", "-f", *TESTS], cwd=copy, capture_output=True, text=True, env=os.environ, timeout=SECONDS)
        outcome = "survived" if result.returncode == 0 else "caught"
    except subprocess.TimeoutExpired:
        outcome = "hung"  # noticed, because the tests never finish
    shutil.rmtree(copy, ignore_errors=True)
    return {"file": job and job[0], "line": line, "change": what, "outcome": outcome}


def main(output=None):
    (ROOT / "var" / "tmp").mkdir(parents=True, exist_ok=True)
    jobs = [(file, n) for file in FILES for n, _ in enumerate(places(ast.parse((ROOT / "feedcheck" / file).read_text("utf-8"))))]
    with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder, ThreadPoolExecutor(4) as pool:
        if attempt(folder, 0, None)["outcome"] != "survived":
            sys.exit("The tests fail with nothing changed, so the rest would prove nothing.")
        results = list(pool.map(lambda job: attempt(folder, *job), enumerate(jobs, 1)))
    table = {"tried": len(results), "caught": sum(r["outcome"] == "caught" for r in results), "hung": sum(r["outcome"] == "hung" for r in results),
             "survived": [r for r in results if r["outcome"] == "survived"]}
    print(json.dumps(table, indent=1))
    if output:
        Path(output).write_text(json.dumps({**table, "all": results}, indent=1) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main(*sys.argv[1:2])

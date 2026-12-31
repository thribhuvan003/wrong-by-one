"""Frozen synthetic check contract: known truth before corruption, four domains, 50 seeds/type/domain.
Deliberately constructed cases, not sampled real incidents or holdout effectiveness claims."""
from collections import Counter
from fractions import Fraction
from pathlib import Path
import json, random, sqlite3
from feedcheck.gate import check

DOMAINS={"delivery":"rate","payments":"sum","inventory":"sum","telemetry":"rate"}
FAULTS=("clean","same_duplicate","missing","unknown","conflicting","invalid","missing_both","plausible_wrong")

def cases():
    for domain,kind in DOMAINS.items():
        for fault in FAULTS:
            for seed in range(50):
                rng=random.Random(f"wbo-gate-v1/{domain}/{seed}")
                ids=[f"R{i:03}" for i in range(100)]
                values=[rng.randrange(2) if kind=="rate" else rng.randrange(1,1000) for _ in ids]
                truth=(sum(values),len(values))
                rows=[[i,str(v)] for i,v in zip(ids,values)]
                k=rng.randrange(len(ids));value=values[k]; alternate=1-value if kind=="rate" else value+1
                if fault=="same_duplicate":rows.append(rows[k][:])
                if fault=="missing":rows.pop(k)
                if fault=="unknown":rows.append(["X",str(value)])
                if fault=="conflicting":rows.append([ids[k],str(alternate)])
                if fault=="invalid":rows[k][1]="invalid"
                if fault=="missing_both":rows.pop(k);ids.pop(k)
                if fault=="plausible_wrong":rows[k][1]=str(alternate)
                yield domain,kind,fault,seed,ids,rows,truth

def assess(pair,truth,kind):
    if pair[0] is None or pair[1]==0:return "withheld"
    equal=(pair[0]==truth[0]) if kind=="sum" else (Fraction(*pair)==Fraction(*truth))
    return "right" if equal else "wrong"

def strict_sql(ids, rows, kind):
    # Independent SQL baseline for these fixtures (known valid IDs and two columns).
    with sqlite3.connect(":memory:") as db:
        db.executescript("CREATE TABLE expected(id TEXT); CREATE TABLE observed(id TEXT,value TEXT);")
        db.executemany("INSERT INTO expected VALUES (?)",[(i,) for i in ids])
        db.executemany("INSERT INTO observed VALUES (?,?)",rows)
        invalid=db.execute("""SELECT 1 FROM observed WHERE value != printf('%d',CAST(value AS INTEGER))
            OR CAST(value AS INTEGER) NOT BETWEEN 0 AND ? LIMIT 1""",(1 if kind=="rate" else 999999999,)).fetchone()
        mismatch=db.execute("""SELECT id FROM expected EXCEPT SELECT id FROM observed""").fetchone()
        extra=db.execute("""SELECT id FROM observed EXCEPT SELECT id FROM expected""").fetchone()
        conflict=db.execute("SELECT id FROM observed GROUP BY id HAVING count(DISTINCT value)>1 LIMIT 1").fetchone()
        if invalid or mismatch or extra or conflict:return None,None
        return db.execute("SELECT sum(CAST(value AS INTEGER)),count(*) FROM (SELECT id,min(value) AS value FROM observed GROUP BY id)").fetchone()

def main():
    outcomes={f:{"ordinary":Counter(),"strict_sql":Counter(),"gate":Counter()} for f in FAULTS}
    for domain,kind,fault,seed,ids,rows,truth in cases():
        r=check(ids,rows,kind)
        outcomes[fault]["ordinary"][assess((r["plain_sum"],r["plain_count"]),truth,kind)]+=1
        outcomes[fault]["strict_sql"][assess(strict_sql(ids,rows,kind),truth,kind)]+=1
        outcomes[fault]["gate"][assess((r["checked_sum"],r["checked_count"]),truth,kind)]+=1
    output={"scope":"1600 synthetic cases; 4 domains x 8 fault types x 50 fixed seeds; 100 original records/case. Cases were designed to exercise known rules, not independent real incidents. Ordinary counts valid received rows. Gate checks an expected ID list and refuses detectable faults. Strict SQL uses set differences, valid values and group-by conflict checks. Its comparator assumes valid ID formats in these fixtures. Same duplicate is benign for strict SQL and gate. No range.","cases_by_kind":outcomes}
    Path("evidence/gate-v1.json").write_text(json.dumps(output,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(output,indent=2))
if __name__=="__main__":main()

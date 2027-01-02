/* Browser-local counterpart of feedcheck/gate.py. Shared frozen cases verify parity. */
(function(root){
  "use strict";
  const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/u, VALUE=/^(?:0|[1-9][0-9]{0,8})$/u, LIMIT=50000;
  const ISSUES=["invalid_expected","duplicate_expected","invalid_row","unknown_id","conflicting_duplicate","missing","empty_expected"];
  function check(expected,rows,kind){
    if(!["rate","sum"].includes(kind))throw new Error("Choose rate or sum");
    if(expected.length>LIMIT||rows.length>LIMIT)throw new Error("At most 50,000 rows per file");
    const counts=Object.fromEntries(ISSUES.map(k=>[k,0])), evidence=[], wanted=new Map(), seen=new Map();
    function issue(code,id,line){counts[code]++;if(evidence.length<50)evidence.push({kind:code,id:String(id),line});}
    expected.forEach((id,i)=>{
      if(typeof id!=="string"||!ID.test(id)||id.includes("\n")||id.includes("\r"))issue("invalid_expected",id,i+2);
      else if(wanted.has(id))issue("duplicate_expected",id,i+2);else wanted.set(id,i+2);
    });
    if(!wanted.size)issue("empty_expected","",0);
    let duplicates=0,plain_sum=0,plain_count=0;
    rows.forEach((r,i)=>{
      const id=r[0]??"", value=r.length===2?r[1]:"";
      if(typeof id!=="string"||!ID.test(id)||id.includes("\n")||id.includes("\r")||typeof value!=="string"||!VALUE.test(value)||value.includes("\r")||value.includes("\n")||(kind==="rate"&&!["0","1"].includes(value))){issue("invalid_row",id,i+2);return;}
      const number=Number(value);plain_sum+=number;plain_count++;
      if(!wanted.has(id))issue("unknown_id",id,i+2);
      else if(seen.has(id)){if(seen.get(id)===number)duplicates++;else issue("conflicting_duplicate",id,i+2);}
      else seen.set(id,number);
    });
    for(const [id,line] of wanted)if(!seen.has(id))issue("missing",id,line);
    const blocked=Object.values(counts).some(Boolean);
    return {expected:wanted.size,received:rows.length,matched:seen.size,duplicates,counts,evidence,plain_sum,plain_count,
      checked_sum:blocked?null:[...seen.values()].reduce((a,b)=>a+b,0),checked_count:blocked?null:seen.size};
  }
  function parse(text,header){
    if(new TextEncoder().encode(text).length>2000000)throw new Error("File exceeds 2 MB");
    const normalized=text.replace(/^\uFEFF/,"").replace(/\r\n/g,"\n");
    let newlines=0;
    for(let i=0;i<normalized.length;i++){
      if(normalized[i]==="\n"&&++newlines>LIMIT+1)throw new Error("At most 50,000 rows per file");
    }
    if(newlines-(normalized.endsWith("\n")?1:0)>LIMIT)throw new Error("At most 50,000 rows per file");
    const lines=normalized.split("\n");
    if(lines.at(-1)==="")lines.pop();
    if(lines[0]!==header)throw new Error("Required header: "+header);
    const rows=lines.slice(1).map(l=>l.split(","));
    return header==="id"?rows.map(r=>r.join(",")):rows;
  }
  const run=(a,b,kind)=>check(parse(a,"id"),parse(b,"id,value"),kind);
  async function receipt(a,b,kind){
    const result=run(a,b,kind);
    const subtle=globalThis.crypto?.subtle;
    if(!subtle)throw new Error("Receipt download requires HTTPS or localhost.");
    const hash=async text=>Array.from(new Uint8Array(await subtle.digest("SHA-256",new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,"0")).join("");
    const [expected,received]=await Promise.all([hash(a),hash(b)]);
    return {contract:"wbo-gate-v1",metric:kind,decision:result.checked_sum===null?"blocked":"complete",
      sha256:{expected,received},result};
  }
  const api={check,parse,run,receipt};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;else root.WBOGate=api;
})(globalThis);

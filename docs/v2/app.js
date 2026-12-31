"use strict";
const $=id=>document.getElementById(id), examples=window.WBOExamples, gate=window.WBOGate;
let example=examples[0], removed=true;
const codes={invalid_expected:"Invalid expected ID",duplicate_expected:"Duplicate expected ID",invalid_row:"Invalid record",unknown_id:"Unexpected ID",conflicting_duplicate:"Conflicting duplicate",missing:"Missing entry",empty_expected:"Empty expected list"};
const write=(id,value)=>{$(id).textContent=value;};
function format(sum,count,unit){
  if(sum===null||count===null)return "NO NUMBER";
  if(!count)return "NO DATA";
  return unit==="rate"?Number((100*sum/count).toFixed(1)).toString()+"%":unit==="money"?"$"+(sum/100).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2}):sum.toLocaleString("en-US");
}
function li(id,status,style){
  const el=document.createElement("li"),left=document.createElement("span"),right=document.createElement("span");
  left.textContent=id;left.className="mono";right.textContent=status;if(style)el.className=style;
  el.append(left,right);return el;
}
function writeInputs(ids,rows){
  $("expected-input").value=["id",...ids].join("\n");
  $("received-input").value=["id,value",...rows.map(r=>r.join(","))].join("\n");
}
function render(ids,rows,kind,unit,fixture){
  const result=gate.check(ids,rows,kind);const bad=result.checked_sum===null;
  const observed=new Set(rows.map(r=>r[0]));
  const valueLabel=v=>unit==="money"?format(Number(v),1,unit):unit==="rate"&&fixture?(v==="1"?(fixture.key==="telemetry"?"Failed":"On time"):(v==="0"?(fixture.key==="telemetry"?"Successful":"Late"):v)):v;
  write("plain",format(result.plain_sum,result.plain_count,unit));
  write("plain-why","Counts "+result.plain_count.toLocaleString()+" valid received row"+(result.plain_count===1?"":"s")+".");
  $("plain-card").classList.toggle("clean",!bad&&result.plain_sum===result.checked_sum&&result.plain_count===result.checked_count);
  write("checked",format(result.checked_sum,result.checked_count,unit));$("checked").classList.toggle("blocked",bad);
  const missing=result.evidence.find(e=>e.kind==="missing");
  const conflict=result.evidence.find(e=>e.kind==="conflicting_duplicate");
  write("checked-why",bad?(missing?"Missing "+(fixture?fixture.entity.toLowerCase():"entry")+" detected: "+missing.id:conflict?"Conflicting duplicate: "+conflict.id:"File cannot be trusted — see the reason below."):result.duplicates?"Complete · "+result.duplicates+" identical repeat(s) ignored.":"All expected IDs present and consistent.");
  write("expected-count",result.expected.toLocaleString()+" IDs");
  write("received-count",result.received.toLocaleString()+" rows");
  $("expected-list").replaceChildren(...ids.slice(0,8).map(i=>li(i,observed.has(i)?"Received":"Missing",observed.has(i)?"found":"absent")));
  $("received-list").replaceChildren(...rows.slice(0,8).map(r=>li(r[0]||"(empty ID)",valueLabel(r[1]??"Invalid"),"")));
  for(const [id,total] of [["expected-list",ids.length],["received-list",rows.length]])if(total>8)$(id).append(li("+"+(total-8)+" more","",""));
  if(fixture){
    const total=fixture.rows.reduce((s,r)=>s+Number(r[1]),0);
    const actual=document.createElement("b");actual.textContent="Actual "+fixture.metric.toLowerCase()+": "+format(total,fixture.rows.length,unit);
    $("truth").replaceChildren(actual,document.createTextNode(" · Known only in this simulated example."));
    const plainCorrect=kind==="rate"?result.plain_sum*fixture.rows.length===total*result.plain_count:result.plain_sum===total;
    write("plain-why",(plainCorrect?"Correct":"Wrong")+" · "+(kind==="rate"?result.plain_sum+" of "+result.plain_count+" reported "+(fixture.key==="telemetry"?"failed":"on time"):result.plain_count+" reported "+fixture.entity.toLowerCase()+"s"));
    $("truth").hidden=false;
    write("question",fixture.question);write("person",fixture.metric+" · "+fixture.role+" · Synthetic example");
    write("problem",removed?fixture.problem:"All expected records have arrived.");
    write("explanation",removed?"The expected list reveals the missing ID, not its value.":"Both inputs agree. The number can be published.");
    write("restore",removed?"Restore missing "+fixture.entity.toLowerCase():"Remove "+fixture.entity.toLowerCase()+" again");
    $("restore").hidden=false;
  }else{
    $("truth").hidden=true;write("question",kind==="rate"?"Check your reported rate":"Check your reported total");write("person","Your files · Local browser check");
    write("problem",bad?"The report is blocked.":"The completeness checks passed.");
    write("explanation",bad?"Compare the evidence below with the source files.":"This does not establish that the source values are true.");
    $("restore").hidden=true;
  }
  const totalIssues=Object.values(result.counts).reduce((a,b)=>a+b,0);
  const evidence=$("evidence");evidence.replaceChildren();
  const label=document.createElement("strong");
  label.textContent=totalIssues?totalIssues+" issue"+(totalIssues===1?"":"s")+" · ":"No blocking issues · ";
  label.style.color=totalIssues?"var(--warn)":"var(--green)";evidence.append(label);
  if(totalIssues){
    const short=result.evidence.slice(0,4).map(e=>codes[e.kind]+(e.id?": "+e.id:"")+(e.line?" ("+(e.kind==="missing"||e.kind.includes("expected")?"expected":"received")+" file, line "+e.line+")":""));
    evidence.append(document.createTextNode(short.join(" · ")+(totalIssues>4?" · "+(totalIssues-4)+" more":"")));
  }else evidence.append(document.createTextNode(result.matched+" matched IDs"+(result.duplicates?", "+result.duplicates+" identical repeat(s) ignored":"")));
  return result;
}
function selectExample(e){
  example=e;removed=true;
  for(const b of $("scenarios").children)b.setAttribute("aria-pressed",String(b.dataset.key===e.key));
  $("metric-kind").value=e.kind;write("meaning",e.meaning);write("error","");
  for(const id of ["expected-file","received-file"])$(id).value="";
  showExample();
}
function showExample(){
  const rows=example.rows.filter(r=>!removed||r[0]!==example.missing);
  writeInputs(example.expected,rows);
  render(example.expected,rows,example.kind,example.unit,example);
}
for(const e of examples){
  const b=document.createElement("button");b.type="button";b.dataset.key=e.key;b.textContent=e.name;
  b.onclick=()=>selectExample(e);$("scenarios").append(b);
}
$("restore").onclick=()=>{removed=!removed;showExample();};
$("reset").onclick=()=>selectExample(example);
$("open-editor").onclick=()=>{$("editor").open=true;$("editor").scrollIntoView({block:"nearest"});$("expected-input").focus({preventScroll:true});};
for(const [file,input] of [["expected-file","expected-input"],["received-file","received-input"]])$(file).onchange=async()=>{
  const f=$(file).files[0];if(!f)return;
  try{if(f.size>2000000)throw Error("File exceeds 2 MB");$(input).value=await f.text();write("error","Loaded "+f.name+". Click Check files.");}
  catch(e){write("error",e.message);}
};
$("metric-kind").onchange=()=>write("meaning",$("metric-kind").value==="rate"?"1 = event counted, 0 = event not counted":"Nonnegative integer units");
$("run-check").onclick=()=>{
  try{
    const ids=gate.parse($("expected-input").value,"id"),rows=gate.parse($("received-input").value,"id,value"),kind=$("metric-kind").value;
    render(ids,rows,kind,kind==="rate"?"rate":"units",null);
    write("error","");
    for(const b of $("scenarios").children)b.setAttribute("aria-pressed","false");
  }catch(e){
    write("error",e.message);write("checked","NO NUMBER");$("checked").classList.add("blocked");
    write("checked-why","Invalid input file.");write("plain","—");write("plain-why","Input was not processed.");$("truth").hidden=true;write("evidence","File rejected: "+e.message);
    $("expected-list").replaceChildren();$("received-list").replaceChildren();write("expected-count","—");write("received-count","—");write("question","Check your files");write("person","Your files · Local browser check");write("problem","The input could not be read.");write("explanation","Correct the file format and try again.");$("restore").hidden=true;
    for(const b of $("scenarios").children)b.setAttribute("aria-pressed","false");
  }
};
selectExample(example);

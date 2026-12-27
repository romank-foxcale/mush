/* Workspace-local inspector. Inputs and temporary overrides die with this page. */
(() => {
  const launch = document.getElementById("inspect-context");
  const dialog = document.createElement("dialog");
  dialog.id = "mi";
  dialog.setAttribute("aria-labelledby","mi-title");
  dialog.innerHTML = `
    <style>
      #mi { width:min(1040px,96vw); padding:0; max-height:92dvh; border:1px solid var(--line);
        border-radius:13px; color:inherit; box-shadow:0 24px 72px #152a4633 }
      #mi::backdrop { background:#14243866 }
      #mi .top { position:sticky; top:0; background:white; padding:16px 20px 12px; border-bottom:1px solid var(--line); z-index:2 }
      #mi h2 { font-size:18px; margin:0; letter-spacing:-.025em }
      #mi .row { display:flex; flex-wrap:wrap; gap:8px; align-items:center }
      #mi .modes button { border-color:transparent; font-weight:500 }
      #mi button[aria-pressed=true] { background:#edf3ff; color:#194da7 }
      #mi .body { padding:16px 20px 24px }
      #mi [hidden], body.embed #inspect-context { display:none !important }
      #mi label { display:grid; gap:4px; font-size:12px; color:#526075; min-width:0 }
      #mi :is(select,input,textarea) { max-width:100%; min-width:0; border-radius:6px; padding:7px; font:14px system-ui; border:1px solid var(--line) }
      #mi textarea { width:100%; min-height:84px; resize:vertical }
      #mi .card { border-top:1px solid var(--line); padding:12px 0; overflow-wrap:anywhere }
      #mi .stats { background:#f2f6fd; color:#22456f; padding:12px; border-radius:8px; margin:12px 0 }
      #mi pre { font:12px/1.6 ui-monospace,monospace; max-height:50vh; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; color:inherit; background:var(--bg); padding:12px }
      #mi summary { cursor:pointer; font-weight:600; padding:6px 0 }
      #mi .fine { font-size:12px; color:#586679; margin:6px 0 }
      #mi button { overflow-wrap:anywhere; white-space:normal; text-align:left }
      #mi [role=status] { margin:6px 0; color:#526075 }
      #mi [role=status].problem { color:var(--bad) }
      #mi progress { display:block; width:100%; accent-color:var(--accent); height:10px }
      #mi :focus-visible { outline:2px solid var(--accent); outline-offset:2px }
      @media(max-width:600px){#mi .top,#mi .body{padding:12px}#mi .modes button{padding:4px 6px}#mi .row{gap:6px}}
    </style>
    <div class="top"><div class="bar"><h2 id="mi-title">Workspace inspector</h2><button type="button" id="mi-close" autofocus>Close</button></div>
    <div class="row modes" aria-label="Inspector views"></div></div>
    <div class="body"><div id="mi-controls"></div><div role="status"></div><div id="mi-results"></div></div>`;
  document.body.append(dialog);
  const $ = s => dialog.querySelector(s);
  const controls = $("#mi-controls"), results = $("#mi-results"), status = $("[role=status]");
  let request, options, previous, task = "", mode = "Preview", revision = 0;
  function el(parent, tag, text="", cls="") {
    const x = document.createElement(tag);
    x.textContent = text;
    x.className = cls;
    parent.append(x);
    return x;
  }
  function button(parent,text,action,cls="") {
    const b = el(parent,"button",text,cls);
    b.type="button";
    b.onclick=action;
    return b;
  }
  function field(parent,label,values,initial) {
    const wrap = el(parent,"label",label);
    const input = el(wrap,values ? "select" : "input");
    if (values) for (const v of values) el(input,"option",v || "All").value=v;
    if (initial !== undefined) input.value=initial;
    return input;
  }
  function details(parent,label,value) {
    const d = el(parent,"details");
    el(d,"summary",label);
    el(d,"pre",typeof value==="string"?value:JSON.stringify(value,null,2));
    return d;
  }
  async function get(action,args,show) {
    request?.abort();
    request = new AbortController();
    const controller = request, id=++revision;
    status.className="";
    status.textContent="Reading workspace…";
    try {
      await firstState;
      if (id!==revision) return;
      const res = await fetch("/api/intelligence/"+action,{method:"POST",signal:controller.signal,
        headers:{"Content-Type":"application/json"},body:JSON.stringify({...args,base:S.base})});
      const body = await res.json();
      if (id!==revision) return;
      if (!body.ok) throw new Error(body.errors?.[0]?.message || "Refresh the workspace and retry.");
      status.textContent="";
      results.replaceChildren();
      show(body.data);
    } catch(e) {
      if (id!==revision || controller.signal.aborted) return;
      results.replaceChildren();
      status.className="problem";
      status.textContent=e.message;
    }
  }
  function compare(row,base) {
    if (!base) return;
    const ids = r=>new Set([...r.sources.filter(x=>x.selected).map(x=>x.id),...Object.keys(r.skills)]);
    const a=ids(base),b=ids(row);
    const removed=[...a].filter(k=>!b.has(k)), added=[...b].filter(k=>!a.has(k));
    const sizes=new Map(base.sources.filter(x=>x.selected).map(x=>[x.id,x.tokens]));
    const shorter=row.sources.filter(x=>x.selected && sizes.get(x.id)>x.tokens).map(x=>x.id);
    const versions=new Map(base.sources.map(x=>[x.id,x.revision]));
    const changed=row.sources.filter(x=>versions.has(x.id)&&versions.get(x.id)!==x.revision).map(x=>x.id);
    const delta=row.estimate-base.estimate;
    details(results,`Compared with ${base.snapshot.slice(0,8)} · ${delta>=0?"+":""}${delta} tokens · +${added.length} / −${removed.length}`,{added,removed,shorter,changed});
  }
  function preview() {
    const text=el(el(controls,"label","Task"),"textarea");
    text.placeholder="Describe the request, acceptance criteria and affected files";
    text.value=task;
    const row=el(controls,"div","","row");
    const role=field(row,"Role",options.roles),agent=field(row,"Model",options.models);
    const area=field(row,"Area",["",...options.areas]);
    const limit=field(row,"Context limit",null,"");
    limit.type="number";limit.placeholder="Model default";limit.style.width="130px";
    const variant=field(row,"Compare",["Planner","Legacy retrieval","No optional skills"]);
    const step=field(row,"Flow step",["",...options.steps.map(x=>x.flow+" / "+x.node)]);
    step.options[0].textContent="Role only";
    const job=field(row,"Job",[]);
    job.parentNode.hidden=true;
    const extra=el(controls,"details");
    el(extra,"summary","Optional diff for retrieval and risk assessment");
    const diff=el(extra,"textarea");
    diff.placeholder="Paste a unified diff (simulation only)";
    diff.maxLength=64000;
    diff.oninput=()=>{revision++;request?.abort();status.textContent="Diff changed. Refresh the preview.";};
    const examples=el(controls,"details");
    examples.hidden=true;
    function drawInputs(target){
      examples.replaceChildren();
      examples.hidden=!target?.upstream.length;
      if(examples.hidden)return;
      el(examples,"summary","Simulate earlier step outputs");
      el(examples,"p","Paste sample text to test the handoff. Blank inputs use placeholders. These examples stay out of live runs.","fine");
      for(const name of target.upstream){
        const t=el(el(examples,"label",name),"textarea");
        t.dataset.source=name;t.maxLength=64000;
        t.oninput=()=>{revision++;request?.abort();status.textContent="Example changed. Refresh the preview.";};
      }
    }
    step.onchange=()=>{
      const target=options.steps[step.selectedIndex-1];
      drawInputs(target);
      role.disabled=!!target;
      if(target)role.value=target.role;
      job.replaceChildren();
      for(const name of target?.jobs||[])el(job,"option",name||"Default");
      job.parentNode.hidden=!job.options.length;
      pin.clear();exclude.clear();
      if(text.value.trim())run(false);
    };
    const pin=new Set(),exclude=new Set();
    const actions=el(controls,"div","","row");
    actions.style.marginTop="12px";
    button(actions,"Preview context",()=>run(false),"primary");
    button(actions,"Show redacted prompt",()=>run(true));
    button(actions,"Clear overrides",()=>{pin.clear();exclude.clear();run(false);});
    el(controls,"div",`Local simulation · ${options.enabled?"Pilot enabled":"Live pilot disabled"} · No model calls. Overrides stay local until applied. Session history and future tool results are unknown.`,"fine");
    text.oninput=()=>{task=text.value; revision++;request?.abort(); status.textContent="Task changed. Refresh the preview.";};
    for(const f of [agent,role,area,variant,limit,job]) f.onchange=()=>{if(text.value.trim())run(false);};
    function run(show) {
      task=text.value;
      const target=options.steps[step.selectedIndex-1];
      const upstream=Object.fromEntries([...examples.querySelectorAll("textarea")].filter(t=>t.value.trim()).map(t=>[t.dataset.source,t.value]));
      const query={upstream,flow:target?.flow,node:target?.node,job:Math.max(0,job.selectedIndex),diff:diff.value,agent:agent.value,role:role.value,task,show,limit:limit.value,areas:area.value?[area.value]:[],
        legacy:variant.selectedIndex===1,control:variant.selectedIndex===2,pin:[...pin],exclude:[...exclude]};
      get("preview",query,r=>{
        const stats=el(results,"div",`${r.estimate.toLocaleString()} / ${r.budget.available.toLocaleString()} input tokens estimated · ${r.access} · ${r.snapshot.slice(0,12)}`,"stats");
        const bar=el(stats,"progress");bar.max=r.budget.available;bar.value=r.estimate;bar.setAttribute("aria-label","Estimated input");
        el(stats,"div",`${r.advice.profile} · ${r.advice.reason}. ${r.advice.suggestion}.`,"fine");
        if(r.step)el(stats,"div",r.step.flow+" / "+r.step.node+" · "+r.role+(r.job?" · "+r.job:"")+" · Simulated step","fine");
        if(r.examples?.length)el(stats,"div","Simulated handoffs ("+r.delivery_mode+") — "+r.examples.join(", "),"fine");
        if(r.missing?.length)el(stats,"div","Missing inputs use placeholders — "+r.missing.join(", "),"fine");
        if(r.unmatched?.length)el(stats,"div","No direct code evidence in this preview for "+r.unmatched.join(", ")+". Check the workspace, area and indexed revision. A filename in the task alone does not supply the file.","fine");
        el(stats,"div",r.required_tokens.toLocaleString()+" required input · "+(r.budget.limit-r.budget.available).toLocaleString()+" reserved · "+r.budget.limit.toLocaleString()+" total limit","fine");
        compare(r,previous);previous={...r,text:undefined};
        details(results,"Input budget and reserves",r.budget);
        details(results,"Skills and eligibility",{selected:r.skills,candidates:r.skills_detail,reads:"Unknown"});
        const preferred=r.models.find(m=>m.preferred);
        el(results,"div",preferred ? "Higher observed first-pass rate for "+preferred.name+" · current selection unchanged" :
          "No clear first-pass advantage in comparable tasks. Keeping your selected model.","fine");
        details(results,"Model history · 10 comparable tasks required for pass rates",r.models);
        const beforeApply=revision;
        if (options.enabled && (query.pin.length||query.exclude.length) && !Object.keys(upstream).length && !query.diff && !query.limit && !query.control && !query.legacy)
          button(results,"Apply overrides to next matching run",()=>{
            if(beforeApply!==revision||text.value!==query.task||diff.value!==query.diff) {status.textContent="Task changed. Preview it again.";return;}
            get("apply",{...query,snapshot:r.snapshot},()=>{status.textContent="Saved for the next new run with this task and area within 24 hours. Applies to this role and model, limited to the selected step and job when specified.";});
          });
        if (r.text) details(results,"Redacted prompt",r.text).open=true;
        if (!r.sources.length) el(results,"div","No optional graph sources matched.","fine");
        let offset=0;
        function more(){
        for (const x of r.sources.slice(offset,offset+25)) {
          const card=el(results,"div","","card");
          el(card,"strong",x.id);
          el(card,"div",`${x.selected?"Included":"Skipped"} · ${x.reason} · ${x.tokens} tokens · ${[...new Set([x.scope||"workspace",x.authority])].join(" · ")}`,"fine");
          el(card,"div",x.trace.join(" · "));
          if(x.required){el(card,"div","Required by this step","fine");continue;}
          const group=el(card,"div","","row");
          for (const [label,set,other] of [["Pin",pin,exclude],["Exclude",exclude,pin]]) {
            const b=button(group,label,()=>{other.delete(x.id);set.has(x.id)?set.delete(x.id):set.add(x.id);run(false);});
            b.setAttribute("aria-pressed",set.has(x.id));
          }
        }
        offset+=25;
        if(offset<r.sources.length){
          const next=button(results,"Show more sources",()=>{next.remove();more();});
        }
        }
        more();
      });
    }
    text.focus();
  }
  function graphView() {
    const row=el(controls,"div","","row"), view=field(row,"View",options.views),area=field(row,"Area",["",...options.areas]),q=field(row,"File, symbol or title");
    let key="", offset=0, stack=[];
    function reset(){key="";offset=0;stack=[];read();}
    button(row,"Search",reset,"primary");
    const back=button(row,"Back",()=>{[key,offset]=stack.pop()||["",0];read();});
    view.onchange=area.onchange=reset;
    q.onkeydown=e=>{if(e.key==="Enter")reset();};
    function read(){
      back.disabled=!stack.length;
      get("graph",{id:key,offset,search:key?"":q.value,view:view.value,area:area.value},r=>{
        const x=r.detail;
        if(x.id) {
          el(results,"h3",x.title);
          if(view.value==="Impact")el(results,"div","Up to three links away · arrows show the recorded direction","fine");
          el(results,"div",x.text,"card");
          el(results,"div",[x.id,x.state,x.why,x.decision].filter(Boolean).join(" · "),"fine");
          for (const source of x.evidence||[]) details(results,source.path||source.title,source.text);
          if(x.next?.length) {
            const d=el(results,"details");
            el(d,"summary","Review guidance");
            const state=field(d,"Action",x.next),actor=field(d,"Reviewer"),method=field(d,"Evidence or verification method"),replacement=field(d,"Replacement ID if superseding");
            button(d,"Record decision",()=>{
              if(confirm(`Record ${state.value} for ${x.id}? This can affect future retrieval.`))
                get("decide",{id:x.id,rev:x.rev,previous:x.decision,state:state.value,actor:actor.value,method:method.value,replacement:replacement.value},read);
            });
          }
        }
        if(r.truncated)el(results,"p","Showing a bounded impact sample. Open an item to explore from there.","fine");
        if(!r.rows.length)el(results,"p","No matching items in this neighborhood.");
        for(const item of r.rows) {
          const card=el(results,"div","","card");
          button(card,item.title||item.id,()=>{stack.push([key,offset]);key=item.id;offset=0;read();});
          el(card,"div",[item.area,item.kind,item.path||item.id,item.state,item.why,...item.links.map(l=>l.src+" → "+l.kind+" → "+l.dst)].filter(Boolean).join(" · "),"fine");
        }
        pager(offset,r.more,n=>{offset=n;read();},40);
      });
    }
    read();
  }
  function pager(n,more,fn,size=20){
    const row=el(results,"div","","row");
    if(n)button(row,"Previous",()=>fn(n-size));
    if(more)button(row,"Next",()=>fn(n+size));
  }
  function history(offset=0){
    get("history",{offset},r=>{
      if(!r.rows.length)el(results,"p","No recorded calls. Older sessions still have their original context view.");
      if(r.patterns.length)details(results,"Recurring failures on this page",r.patterns);
      for(const x of r.rows) {
        const card=el(results,"div","","card");
        el(card,"strong",`${x.role} · ${x.model} · attempt ${x.attempt} · ${x.status}`);
        el(card,"div",`${x.run} / ${x.node} · ${x.seconds??"?"} s · ${x.fresh??"?"} fresh + ${x.cached??"?"} cached · ${x.output??"?"} output`,"fine");
        if(previous)button(card,"Compare with preview",()=>compare(x,previous));
        details(card,"Evidence, skills and outcome",x);
      }
      pager(offset,r.more,history);
    });
  }
  function outcomes(){
    get("outcomes",{},r=>{
      el(results,"p",r.count+" recent calls · direct gate checks only. Shared failures suggest an investigation, not a cause.","fine");
      if (!r.skills.length && !r.patterns.length) el(results,"p","No skill revisions or recurring failures in the sample.");
      for(const x of r.patterns) {
        details(results,x.category+" · "+x.runs.length+" runs · investigate "+x.remedy,x);
      }
      for(const x of r.skills) {
        const card=el(results,"div","","card");
        el(card,"strong",x.name+" · "+x.revision.slice(0,12));
        el(card,"div",x.calls+" calls · "+(x.reads??"Unknown")+" observed accesses · "+x.passed+"/"+x.checks+" gates passed · "+x.confidence,"fine");
        details(card,"Roles, runs and token estimates",x);
      }
    });
  }
  function resources(pause,cancel){
    get("resources",{pause,cancel},x=>{
      el(results,"div",`${x.free_gb??"?"} GiB available · ${x.process_mb??"?"} MiB UI process · ${x.active} leases · ${x.queued} queued`,"stats");
      el(results,"p",`${x.mode} · ${x.reason} · ${new Date(x.timestamp*1000).toLocaleTimeString()}`);
      el(results,"div","Unknown readings are shown as ?. WSL, Docker and child memory are not added to host totals. Free RAM or resume admission if the queue stalls.","fine");
      button(results,"Refresh",()=>resources());
      if(options.enabled)button(results,x.paused?"Resume queue":"Pause new calls",()=>resources(!x.paused));
      if(options.enabled && x.waiting.length){
        el(results,"h3","Waiting in this workspace");
        for(const entry of x.waiting){
          const row=el(results,"div","","row");
          el(row,"span",entry.kind+" · "+entry.ticket.slice(0,8)+" · "+entry.seconds+"s");
          button(row,"Cancel queued request",()=>{
            if(confirm("Cancel this waiting request? The run will need to be resumed."))resources(undefined,entry.ticket);
          });
        }
      }
      details(results,"Telemetry",x);
    });
  }
  const tips={
    Preview:"Start with the task as you would give it to an agent. Choose a saved flow step for its skills and named inputs. Show the redacted prompt to check important rules. Change the model to see what fits. Apply is the only preview action that saves choices for a run.",
    Calls:"Open a recorded attempt to trace its evidence and skill revisions. Compare it with your last preview. A fallback can change file access and the token budget. Missing usage means the provider did not report it or tracking was unavailable.",
    Outcomes:"Check whether the same failure recurs across distinct tasks. A gate is a direct validation check. A skill used mostly for difficult work may appear in more failures. Test a proposed change before drawing conclusions.",
    Evidence:"Search for a decision, file or task. Open it to follow its evidence. Impact follows up to three links. Review actions change future retrieval and are tied to the source revision.",
    Resources:"Active and queued totals cover participating processes for this account. The memory reading is for the workspace UI process. Pause prevents new admissions to this workspace. Resume the queue when ready."
  };
  const modes={"Preview":preview,"Calls":history,"Outcomes":outcomes,"Evidence":graphView,"Resources":resources};
  function switchTo(key){
    request?.abort();revision++;mode=key;
    controls.replaceChildren();results.replaceChildren();status.textContent="";
    for(const b of $(".modes").children)b.setAttribute("aria-pressed",b.textContent===key);
    const help=el(controls,"details");
    el(help,"summary","How to use "+key);
    el(help,"p",tips[key],"fine");
    modes[key]();
  }
  for(const k of Object.keys(modes))button($(".modes"),k,()=>switchTo(k));
  $("#mi-close").onclick=()=>dialog.close();
  dialog.onclose=()=>{revision++;request?.abort();results.replaceChildren();if(!EMBED)launch.focus();};
  if (EMBED && parent!==window) {
    window.addEventListener("message",e=>{
      if (e.source!==parent || e.data?.mush!=="inspect") return;
      if (!dialog.open) launch.click();
      parent.postMessage({mush:"inspector-open"},e.origin);
    });
    parent.postMessage({mush:"inspector-ready"},"*");
  }
  launch.onclick=()=>{dialog.showModal();get("options",{},data=>{options=data;switchTo(mode);});};
})();

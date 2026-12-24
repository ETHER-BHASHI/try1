(function(){
const F=document.getElementById('prform'); if(!F) return;
const pubs=JSON.parse(document.getElementById('pubs-json').textContent);
const sel=document.getElementById('pub_select');
const SNAP=['pay_to','publisher_address','bank_account_name','bank_account_holder','bank_address','bank_number','aba_number','sort_code_bic','fax_tax_info'];
const MAP={publisher_address:'address'};
function fillPub(force){
  const p=pubs.find(x=>String(x.pub_id)===sel.value); if(!p) return;
  F.pub_id.value=p.pub_id; F.publisher_name.value=p.name;
  SNAP.forEach(k=>{const el=F[k]; const v=p[MAP[k]||k]||''; if(force||!el.value) el.value=v; el.classList.remove('ai');});
  if(force){ if(p.default_currency) F.currency_type.value=p.default_currency;
    if(p.default_payment_mode) F.payment_mode.value=p.default_payment_mode;
    if(p.default_gst_treatment) F.gst_treatment.value=p.default_gst_treatment;
    if(p.default_gst_rate!==null&&p.default_gst_rate!=='') F.gst_rate.value=p.default_gst_rate;
    if(p.default_series) F.series.value=p.default_series; }
  refresh();
}
sel.addEventListener('change',()=>fillPub(true));
// financial year follows PR date unless typed
const fy=F.financial_year;
function autoFY(){ if(fy.dataset.touched) return; const d=F.pr_date.value; if(d.length<7) return;
  const y=+d.slice(0,4), m=+d.slice(5,7), s=m>=4?y:y-1; fy.value=s+'-'+String((s+1)%100).padStart(2,'0'); }
fy.addEventListener('input',()=>fy.dataset.touched=1); F.pr_date.addEventListener('change',autoFY);
// ES lines
const tb=document.getElementById('lines-body');
function addLine(v){v=v||{};const tr=document.createElement('tr');
 tr.innerHTML=`<td><select name="line_part"><option>CSIR</option><option>DST</option><option>MoES</option></select></td>
 <td><input name="line_label" placeholder="e.g. CSIR-19"></td><td><input name="line_period" placeholder="period"></td>
 <td><input name="line_amount" class="n" placeholder="0.00"></td><td><button type="button" class="btn sec" title="remove row">×</button></td>`;
 tr.querySelector('select').value=v.part||'CSIR'; tr.querySelector('[name=line_label]').value=v.inst_label||'';
 tr.querySelector('[name=line_period]').value=v.period||''; tr.querySelector('[name=line_amount]').value=v.amount??'';
 tr.querySelector('button').onclick=()=>{tr.remove();refresh()}; tb.appendChild(tr);}
window.addLine=addLine; (JSON.parse(document.getElementById('lines-json').textContent)).forEach(addLine);
document.getElementById('add-line').onclick=()=>addLine();
document.getElementById('sum-lines').onclick=()=>{ const tot={CSIR:0,DST:0,MoES:0},lab={CSIR:[],DST:[],MoES:[]};
 [...tb.rows].forEach(r=>{const p=r.querySelector('[name=line_part]').value;tot[p]+=parseFloat((r.querySelector('[name=line_amount]').value||'0').replace(/,/g,''))||0;
  const l=r.querySelector('[name=line_label]').value.replace(/\s*#\s*$/,'').trim(); if(l&&!lab[p].includes(l))lab[p].push(l);});
 [['CSIR','csir'],['DST','dst'],['MoES','moes']].forEach(([p,k])=>{ if(tot[p]){F[k+'_amount'].value=tot[p].toFixed(2); F[k+'_lab_no'].value=lab[p].join(', ');}});
 F.currency_value.value=(tot.CSIR+tot.DST+tot.MoES).toFixed(2); refresh(); };
// ES tables -> hidden JSON (so the OM prints exactly what is in these boxes)
const estField=document.getElementById('es_tables_json');
function readTable(tb){return [...tb.rows].map(tr=>[...tr.cells].map(td=>{const ta=td.querySelector('textarea');
  const c={t:ta.value,rs:td.rowSpan||1,cs:td.colSpan||1}; if(ta.dataset.b) c.b=true; if(ta.dataset.a) c.a=ta.dataset.a; return c;}));}
function collectTables(){ const box=document.getElementById('est-main'); if(!box) return;
  const mt=box.querySelector('table.est'); const mode=(document.querySelector('input[name=es_mode]:checked')||{}).value||'text';
  const plans=[]; document.querySelectorAll('.est-plan').forEach(b=>{const t=b.querySelector('table.est'); plans.push({part:b.querySelector('.est-part').value,
    title:b.querySelector('.est-title').value,rows:t?readTable(t):[],note:b.querySelector('textarea.note').value,image:b.dataset.image||''});});
  const o={mode:mode,main:{rows:mt?readTable(mt):[],image:box.dataset.image||''},main_note:document.getElementById('est-main-note').value,plans:plans};
  if(!o.main.rows.length&&!o.main.image&&!plans.length){ return; }          // nothing to store: keep the field as the server wrote it
  estField.value=JSON.stringify(o);}
// --- mark a table on the ES page
(function(){ const mark=document.getElementById('est-mark'); if(!mark) return;
  const page=document.getElementById('est-page'), img=document.getElementById('est-page-img'), rect=document.getElementById('est-rect');
  const msg=document.getElementById('est-mark-msg'); let a=null, sel=null;
  function pos(e){const r=img.getBoundingClientRect(); return [Math.min(Math.max((e.clientX-r.left)/r.width,0),1),Math.min(Math.max((e.clientY-r.top)/r.height,0),1)];}
  function draw(){ if(!sel){rect.hidden=true;return;} rect.hidden=false; const w=img.clientWidth,h=img.clientHeight;
    rect.style.left=(Math.min(sel[0],sel[2])*w)+'px'; rect.style.top=(Math.min(sel[1],sel[3])*h)+'px';
    rect.style.width=(Math.abs(sel[2]-sel[0])*w)+'px'; rect.style.height=(Math.abs(sel[3]-sel[1])*h)+'px'; }
  page.addEventListener('pointerdown',e=>{a=pos(e); sel=[a[0],a[1],a[0],a[1]]; page.setPointerCapture(e.pointerId); draw(); e.preventDefault();});
  page.addEventListener('pointermove',e=>{ if(!a) return; const p=pos(e); sel=[a[0],a[1],p[0],p[1]]; draw(); });
  page.addEventListener('pointerup',()=>{a=null;});
  function setPic(box,rel){ box.dataset.image=rel; const holder=box.querySelector('.estimg');
    holder.innerHTML=''; const im=document.createElement('img'); im.className='estpic'; im.src=(window.NKRC_BASE||'')+'/es-image?p='+encodeURIComponent(rel)+'&t='+Date.now(); holder.appendChild(im); }
  function planBox(part){ let b=[...document.querySelectorAll('.est-plan')].find(x=>x.querySelector('.est-part').value===part);
    if(!b) b=[...document.querySelectorAll('.est-plan')].find(x=>!x.dataset.image);
    if(!b){ b=document.createElement('div'); b.className='estbox est-plan'; b.dataset.image='';
      b.innerHTML='<div class="estrow"><h3 style="margin:0">Payment plan table</h3><label style="margin:0">for part</label><select class="est-part"><option value="">(choose)</option><option>CSIR</option><option>DST</option><option>MoES</option></select><input type="text" class="est-title" placeholder="heading as in the ES (typed version only)" style="flex:1;min-width:220px"></div><div class="estimg"></div><textarea class="note" rows="1" hidden></textarea>';
      document.getElementById('est-plans').appendChild(b); }
    b.querySelector('.est-part').value=part; return b; }
  async function send(kind){ if(!sel||Math.abs(sel[2]-sel[0])<0.03||Math.abs(sel[3]-sel[1])<0.01){msg.textContent='Drag a rectangle on the page first.';return;}
    msg.textContent='Cutting...'; const part=document.getElementById('est-plan-part').value;
    const r=await fetch((window.NKRC_BASE||'')+'/doc/'+mark.dataset.doc+'/crop',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({kind:kind,page:0,x0:sel[0],y0:sel[1],x1:sel[2],y1:sel[3]})}); const j=await r.json();
    if(!r.ok){msg.textContent=j.error||'Could not cut that area.';return;}
    if(kind==='main'){ setPic(document.getElementById('est-main'),j.image); } else { setPic(planBox(part),j.image); }
    const pic=document.querySelector('input[name=es_mode][value=picture]'); pic.disabled=false; pic.checked=true;
    msg.textContent='Done - '+(kind==='main'?'main table':'payment plan for '+part)+' set. Save to keep it.'; sel=null; draw(); collectTables(); }
  document.getElementById('est-use-main').onclick=()=>send('main'); document.getElementById('est-use-plan').onclick=()=>send('plan');
})();
F.addEventListener('input',collectTables); F.addEventListener('change',collectTables); F.addEventListener('submit',collectTables); collectTables();
function grow(ta){ta.style.height='auto'; ta.style.height=(ta.scrollHeight+2)+'px';}
document.querySelectorAll('.estbox textarea').forEach(grow); F.addEventListener('input',e=>{ if(e.target.closest&&e.target.closest('.estbox')&&e.target.tagName==='TEXTAREA') grow(e.target); });
// live preview
let t; function refresh(){clearTimeout(t); t=setTimeout(async()=>{
  const r=await fetch((window.NKRC_BASE||'')+'/api/preview',{method:'POST',body:new FormData(F)}); if(!r.ok) return; const j=await r.json();
  const box=document.getElementById('preview'); box.innerHTML='';
  if(!j.parts.length){box.innerHTML='<p class="mute">Enter a CSIR / DST / MoES amount to see the figures.</p>';}
  j.parts.forEach(p=>{const d=document.createElement('div'); d.className='pv';
   d.innerHTML=`<h3>${p.part} part &middot; ${p.ccy}</h3><table><tr><td>Main</td><td class=n>${p.main_fc}</td>${p.foreign?`<td class=n>&#8377; ${p.main_inr}</td>`:''}</tr>
   <tr><td>GST</td><td class=n>${p.gst_fc}</td>${p.foreign?`<td class=n>&#8377; ${p.gst_inr}</td>`:''}</tr>
   <tr><td><b>Total</b></td><td class=n><b>${p.total_fc}</b></td>${p.foreign?`<td class=n><b>&#8377; ${p.total_inr}</b></td>`:''}</tr></table>
   <div class="small mute">${p.words}</div>${p.foreign?`<div class="small mute">Voucher / Encl. rounded: &#8377; ${p.total_inr_rounded}</div>`:''}`; box.appendChild(d);});
  document.getElementById('pv-warn').innerHTML=j.warnings.map(w=>`<div class="warn">${w.replace(/</g,'&lt;')}</div>`).join('');
 },250);}
F.addEventListener('input',e=>{e.target.classList.remove('ai'); refresh();}); F.addEventListener('change',refresh);
refresh();
})();

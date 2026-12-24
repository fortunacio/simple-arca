;(() => {
'use strict'
const esc=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'","&#39;")
const b=(id,html,cls='',aria='')=>'<button type="button" class="cursor-interaction '+cls+'" data-go="'+id+'" '+(aria?'aria-label="'+esc(aria)+'"':'')+'>'+html+'</button>'
const tag=(s,c='',i='')=>'<span class="tag '+c+'">'+(i?I(i):'')+s+'</span>'
const ic=(i,c='')=>'<span class="ic '+c+'">'+I(i)+'</span>'
const sub=s=>'<span class="sub">'+s+'</span>', stack=s=>'<div class="stack">'+s+'</div>',sheet=s=>'<div class="sheet">'+s+'</div>',group=s=>'<div class="group">'+s+'</div>',h=s=>'<h2>'+s+'</h2>'
const title=(s,line='')=>'<div><h1>'+s+'</h1>'+(line?sub(line):'')+'</div>'
const top=(a,z)=>'<div class="head">'+a+z+'</div>'
const note=s=>'<p class="note">'+s+'</p>'
const link=(id,s)=>b(id,s,'link')
const cta=(id,s,i='',kind='')=>b(id,(i?I(i):'')+s,'action '+kind)
const item=(id,i,label,line='',side='',tone='',extra='')=>b(id,(i?ic(i,tone):'')+'<span class="grow"><b>'+label+'</b>'+(line?sub(line):'')+'</span>'+(side?'<span class="side">'+side+'</span>':'')+I(extra==='sel'?'circle-check':'chevron-right'),'item '+extra)
const pair=(a,z,c='')=>'<div class="pair '+c+'"><span>'+a+'</span><b>'+z+'</b></div>'
const box=(s,t,c='blue',i='info')=>'<div class="notice '+c+'">'+I(i)+'<div><b>'+s+'</b>'+t+'</div></div>'
const mark=(i,c='')=>'<div class="bubble '+c+'">'+I(i)+'</div>'
const quick=(id,i,s,c='',count=0)=>b(id,'<span class="ic '+c+'">'+I(i)+(count?'<em>'+count+'</em>':'')+'</span>'+s)
const art='<div class="art"><svg viewBox="0 0 150 190" aria-hidden="true"><defs><linearGradient id="ticket" x1=".2" x2=".9" y2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#cacaff"/></linearGradient><linearGradient id="coin" x1="0" x2="1" y2="1"><stop stop-color="#9cf4dc"/><stop offset="1" stop-color="#4bd5bc"/></linearGradient></defs><g fill="none" stroke="#ffffff" opacity=".14"><circle cx="112" cy="101" r="94"/><circle cx="112" cy="101" r="80"/><circle cx="112" cy="101" r="65"/></g><g transform="rotate(12 79 96)"><rect x="46" y="51" width="74" height="99" rx="10" fill="#24207c" opacity=".3"/><rect x="52" y="41" width="73" height="99" rx="9" fill="#afa5fc"/><path d="M39 53q0-9 9-9h57q9 0 9 9v90l-9-6-10 6-10-6-9 6-9-6-10 6-9-6-9 6Z" fill="url(#ticket)"/><g fill="#7461da"><rect x="51" y="59" width="24" height="8" rx="3"/><rect x="51" y="81" width="50" height="4" rx="2" opacity=".48"/><rect x="51" y="91" width="39" height="4" rx="2" opacity=".48"/><rect x="51" y="112" width="32" height="8" rx="2"/></g><path d="M50 104h52" stroke="#9589e0" stroke-dasharray="3 3"/></g><circle cx="105" cy="128" r="25" fill="#29267e" opacity=".45"/><circle cx="106" cy="124" r="25" fill="url(#coin)"/><path d="M112 115h-8a4.5 4.5 0 0 0 0 9h4a4.5 4.5 0 1 1 0 9h-9m7-22v4m0 18v4" stroke="#124861" fill="none" stroke-linecap="round" stroke-width="3.5"/><path d="m33 24 2.5 7L43 34l-7.5 2.8L33 44l-3-7.2-7-2.8 7-3zM129 67l2 5 5 2-5 2-2 5-2-5-5-2 5-2z" fill="#d5ffef"/></svg></div>'

const icons={
  house:'M3 10L12 3 21 10V21H15V14H9V21H3Z',
  wallet:'M20 8V5H5A2 2 0 0 0 3 7V19Q3 21 5 21H20V9H5Q3 9 3 7M21 13H16V17H21Z',
  files:'M7 2H15L20 7V18H7ZM15 2V7H20M3 6V22H16',
  file:'M5 2H14L19 7V22H5ZM14 2V7H19M9 12H15M9 16H15',
  plus:'M5 2H14L19 7V22H5ZM14 2V7H19M9 14H15M12 11V17',
  chart:'M4 21V15M10 21V4M16 21V9M22 21V12',
  trend:'M3 18L10 11L14 15L21 5M15 5H21V11',
  user:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0M5 19Q12 11 19 19',
  calendar:'M3 5H21V21H3ZM3 10H21M8 3V7M16 3V7M8 14H9M14 14H15M8 17H9M14 17H15',
  mail:'M3 5H21V19H3ZM3 6L12 13L21 6',
  shield:'M12 2L21 6V11Q21 18 12 22Q3 18 3 11V6ZM8 12L11 15L16 9',
  bank:'M2 8L12 2L22 8ZM5 11V18M10 11V18M14 11V18M19 11V18M2 21H22',
  bell:'M3 18Q6 14 6 9a6 6 0 0 1 12 0Q18 14 21 18ZM10 21Q12 23 14 21',
  clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6V12L16 14',
  check:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12L11 16L17 9',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11V17M12 7V7.3',
  alert:'M12 3L22 21H2ZM12 10V14M12 17V17.2',
  refresh:'M21 4V10H15M3 20V14H9M21 10a9 9 0 0 0-17-2M3 14a9 9 0 0 0 17 2',
  more:'M4 12h1M11 12h1M18 12h1',back:'M15 5L8 12L15 19',
  'chevron-right':'M9 5L16 12L9 19',arrow:'M3 12H21M14 5L21 12L14 19',
  send:'M2 10L22 2L14 22L10 14ZM10 14L22 2',
  lock:'M5 10H19V21H5ZM8 10V6a4 4 0 0 1 8 0V10M12 14V17',
  qr:'M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H17V17H21M14 20H15M21 20V21',
  loader:'M21 12a9 9 0 1 1-9-9',
  exit:'M11 4H4V20H11M9 12H21M16 7L21 12L16 17'
}
function I(name){
  return '<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+(icons[name==='circle-check'?'check':name]||icons.info)+'"/></svg>'
}
const tg=window.Telegram?.WebApp, root=document.getElementById('arca')
const header=root.querySelector('header'), view=root.querySelector('main'), nav=root.querySelector('nav')
const notice=document.getElementById('notice')
const sections=[['home','house','Inicio'],['payments','wallet','Pagos'],['bills','files','Facturas'],['stats','chart','Categoría'],['me','user','Cuenta']]
const format=(n,d=2)=>n==null||!Number.isFinite(+n)?'Sin dato':'$'+Number(n).toLocaleString('es-AR',{minimumFractionDigits:d,maximumFractionDigits:d})
const amount=n=>'<span class="amount">'+format(n).replace(/,(\d\d)$/, '<small>,$1</small>')+'</span>'
const date=s=>s?esc(s.slice(0,10).split('-').reverse().join('/')):'Sin fecha'
const stamp=s=>s?new Date(s).toLocaleString('es-AR',{timeZone:'America/Argentina/Buenos_Aires',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})+' ART':'Sin datos'
const day=s=>new Date(s.slice(0,10)+'T12:00:00')
const calendar=(s,options)=>day(s).toLocaleDateString('es-AR',options)
const cap=s=>s.charAt(0).toUpperCase()+s.slice(1)
const monthName=s=>s&&/^\d{4}-\d\d$/.test(s)?cap(calendar(s+'-01',{month:'long',year:'numeric'})):esc(s||'Sin período')
const big=s=>'<div class="big">'+s+'</div>'
const first=(a,empty='Sin datos disponibles.')=>a.length?group(a.join('')):note(empty)
const welcome=(icon,t,d,c='')=>'<div class="center">'+mark(icon,c)+title(t,d)+'</div>'
const shortDate=d=>calendar(d,{day:'numeric',month:'short'})
const warning=(t,d)=>box(t,d,'warn','alert')
const num=(n,k=2)=>String(n).padStart(k,'0')
const billNumber=v=>num(v.point_of_sale,5)+'-'+num(v.number,8)
let state, page='loading', trail=[], loading=false, timer, checks=0, job, net, doc, blob, current, selected,
    draft, client, templateList=[], receipts=[], drafts=[], more=false, selectedMonth, monthBills=[], monthMore,
    selectedSource, setupURL, selectedMessage, selectedDue, seen=false
const waitStates=['QUOTING','QUOTE_REQUESTED','GENERATION_REQUESTED','GENERATING']
const generating=j=>['GENERATION_REQUESTED','GENERATING'].includes(j?.status)
const ongoing=j=>waitStates.includes(j?.status)
const src=k=>state.sources[k]
const sf=()=>state.sf
const due=()=>sf().due
const recent=()=>due()?sf().jobs.find(j=>j.period===due().period):
    sf().jobs.find(j=>!j.period_paid&&['GENERATED','UNKNOWN','GENERATING','GENERATION_REQUESTED'].includes(j.status))
const paid=()=>state.payments.filter(p=>p.status==='PAID'&&!p.is_sub_vep)
const error=t=>{notice.textContent=t;notice.hidden=false}
const status=(k)=>src(k)?.ok?'Al día':src(k)?'Revisar':'Sin configurar'
function sourceAlert(k){
  const s=src(k)
  if(!s)return box('Sin configurar','Esta consulta todavía no está habilitada.')
  return s.ok?'':warning('Revisá la conexión',esc(s.text)) + link('sources','Ver estado')
}
async function api(action,args={}){
  if(!tg?.initData)throw Error('Abrí la app desde el chat de Simple ARCA.')
  const response=await fetch('/api',{method:'POST',credentials:'omit',cache:'no-store',
    headers:{'Content-Type':'application/json','Authorization':'tma '+tg.initData},
    body:JSON.stringify({...args,action})})
  if(response.status===401){
    state=null
    to('denied')
    throw Error('Cerrá la app y volvé a abrirla desde tu chat autorizado.')
  }
  if(response.status===403)throw Error('Tu cuenta no tiene permiso para esta acción.')
  if(response.ok&&action==='pdf')return response.blob()
  const data=await response.json()
  if(!response.ok)throw Error(data.error||'No pude verificar la operación. Actualizá el estado.')
  return data
}
async function refresh(){
  state=await api('state')
  if(!state.connected){draft=client=null;receipts=[];templateList=[];job=null;return}
  selectedMonth=state.billing.months[selectedMonth]!==undefined?selectedMonth:state.today.slice(0,7)
  net=state.networks[0].id
}
const eventCount=()=>state.messages.length+Object.values(state.sources).filter(s=>!s.ok).length+
  (due()||recent()||state.mono.pending||+state.mono.overdue>0?1:0)
function hero(){
  const d=due(),j=recent(),m=state.mono, agenda=state.agenda[0]
  let flag,info,value,label,action,text,ok=false
  if(j&&['GENERATED','UNKNOWN','EXPIRED'].includes(j.status)||ongoing(j)){
    flag=({GENERATED:'VEP pendiente de pago',UNKNOWN:'Emisión sin confirmar',EXPIRED:'VEP vencido'})[j.status]||'En proceso'
    info='Ingresos Brutos · '+monthName(j.period)
    value=j.total?amount(j.total):big('Consultando')
    label=j.status==='GENERATED'?'Total del VEP':'Revisá el estado antes de continuar'
    action='active';text=j.status==='GENERATED'?'Ver VEP':'Ver estado'
  }else if(d&&(!agenda||agenda.due_date>=d.due_date||d.due_date<state.today||j?.status==='QUOTED')){
    const fresh=src('SANTA_FE_IIBB')?.ok
    flag=!fresh?'Datos sin actualizar':(d.due_date<state.today?'Venció el ':'Vence el ')+shortDate(d.due_date)
    info='Ingresos Brutos · '+monthName(d.period)
    value=amount(d.amount);label='Capital · Sin intereses'
    action=fresh&&state.pay?'active':'iibb'
    text=action==='iibb'?'Ver detalle':j?.status==='QUOTED'?'Revisar VEP':j?.status==='ERROR'?'Ver consulta':'Preparar VEP'
  }else if(m.pending||+m.overdue>0||+m.processing>0){
    flag='Monotributo';info=m.pending?'Pago confirmado':'Saldo en cuenta corriente'
    value=m.pending?big('En revisión'):amount(m.debtor_total)
    label=m.pending?'No repitas el pago.':'Verificá el detalle en ARCA.'
    action='mono';text='Ver detalle'
  }else if(agenda){
    flag='Próximo vencimiento';info=esc(agenda.tax)+' · '+monthName(agenda.period)
    value=amount(agenda.amount);label='Vence el '+date(agenda.due_date);action='agenda';text='Ver agenda'
  }else{
    ok=src('ARCA_CCMA')?.ok&&src('SANTA_FE_IIBB')?.ok&&sf().complete&&+m.debtor_total===0
    flag='Monotributo e Ingresos Brutos';info=ok?'Sin cuotas vencidas':'Estado de tus consultas'
    value=big(ok?'Al día':'Para revisar');label=ok?'Según los últimos pagos registrados':'Consultá los últimos datos disponibles'
    action=ok?'payments':sf().missing.length?'iibb':'sources';text=ok?'Ver pagos':'Ver detalle'
  }
  return '<section class="hero '+(ok?'paid':'')+'">'+art+'<div class="eyebrow">'+I(ok?'check':'clock')+flag+'</div><h2>'+info+'</h2>'+value+'<span class="meta">'+label+'</span>'+b(action,text+I('arrow'))+'</section>'
}
function home(){
  const values=Object.values(state.billing.months).slice(-7)
  const collected=values.at(-1), max=Math.max(1,...values)
  return top(title('Hola'+(state.name?', '+esc(state.name):''),cap(calendar(state.today,{weekday:'long',day:'numeric',month:'long'}))),
    b('events',I('bell')+(!seen&&eventCount()?'<i class="dot"></i>':''),'alertbtn','Avisos de Telegram'))+
    (!state.portal&&state.setup?group(item('access','lock','Completá tu acceso','Ingresá con Tailscale','','warn')):'')+hero()+
    '<div class="quick">'+quick(state.emit?'choose':'bills',state.emit?'plus':'files',state.emit?'Nueva factura':'Mis facturas')+
    quick('agenda','calendar','Vencimientos','blue')+quick('inbox','mail','Bandeja','good',state.messages.length)+'</div>'+
    stack(top(h('Tu actividad'),link('sources','Ver estado'))+group(
      item('mono','shield','Monotributo',state.mono.pending?'Pago en conciliación':'Saldo · '+format(state.mono.debtor_total),
        tag(!src('ARCA_CCMA')?.ok?'Revisar':state.mono.pending?'En proceso':+state.mono.debtor_total===0?'Al día':'Ver saldo',+state.mono.debtor_total===0?'good':'warn'),'good')+
      item('billing','chart','Facturación',collected!=null?format(collected,0)+' este mes':'Ver detalle mensual',
        '<span class="thumb">'+values.map((n,i)=>'<i style="height:'+Math.round(n/max*28)+'px;opacity:'+(i===6?1:.35)+'"></i>').join('')+'</span>')+
      item('iibb','bank','Ingresos Brutos','Santa Fe · Régimen simplificado','','blue')))+
    link('refresh',I('refresh')+'Actualizar resumen')
}


const paymentItem=(p,i,local=false)=>item((local?'local:':'paid:')+i,'',
  local||p.tax_type==='SANTA_FE_IIBB'?'Ingresos Brutos':p.is_consolidated?'Pago consolidado':esc(p.description||'Pago de ARCA'),
  date(p.paid_on)+(p.period||p.tax_period?' · '+monthName(p.period||p.tax_period):''),format(p.amount))
const jobItem=(j,i)=>item('job:'+i,'file','VEP · '+monthName(j.period),
  j.period_paid?'Período pagado':({EXPIRED:'Vencido',PAID:'Pagado',QUOTED:'Para confirmar',GENERATED:'Falta pagar',ERROR:'Falló la consulta',UNKNOWN:'En revisión'})[j.status]||'En proceso',
  j.total?format(j.total):'')
function payments(){
  const m=state.mono
  return title('Pagos','Impuestos, vencimientos y comprobantes')+
    group(item('iibb','bank','Ingresos Brutos','Santa Fe',tag(!src('SANTA_FE_IIBB')?.ok?'Revisar':recent()?.status==='GENERATED'?'Ver VEP':due()?(due().due_date<state.today?'Vencido':'Próximo'):'Detalle',due()?'warn':'blue'),'blue')+
      item('mono','shield','Monotributo',m.pending?'Pago en conciliación':'Cuenta corriente',format(m.debtor_total),'good')+
      item('agenda','calendar','Vencimientos','Próximas cuotas y atrasos'))+
    stack(top(h('Últimos pagos'),link('history','Ver todos'))+first(paid().slice(0,3).map((p,i)=>paymentItem(p,i)),'Sin pagos confirmados en ARCA.'))+
    group(item('history','files','Pagos en ARCA','VEP, movimientos e imputaciones'))
}
function agenda(){
  const rows=state.agenda.map((d,i)=>item('due:'+i,'calendar',esc(d.tax),date(d.due_date)+' · '+monthName(d.period),format(d.amount),d.due_date<state.today?'warn':'blue'))
  return title('Vencimientos','Cuotas informadas por ARCA y Santa Fe')+
    (state.mono.pending||+state.mono.overdue>0?group(item('mono','shield','Monotributo',state.mono.pending?'Pago por conciliar':'Revisá el saldo','','warn')):'')+
    sourceAlert('ARCA_CCMA')+sourceAlert('SANTA_FE_IIBB')+
    first(rows,'No tengo más vencimientos informados.')+note('Las cuotas pueden tener intereses. Consultá el total antes de generar un VEP.')+link('events','Ver recordatorios')
}
function dueDetail(){
  const d=selectedDue, provincial=d.tax==='Ingresos Brutos'
  return title(esc(d.tax),monthName(d.period))+sheet(stack(amount(d.amount)+pair('Vencimiento',date(d.due_date))))+
    cta(provincial?'iibb':'mono','Ver cuenta y pagos','arrow')+link('events','Ver recordatorios')
}
function history(){
  const rec=state.reconciliation, pending=state.mono.pending
  return title('Pagos en ARCA','Últimos 12 meses · SETI')+sourceAlert('ARCA_SETI')+
    (pending?warning('Pago en conciliación','ARCA confirmó el pago. No lo repitas.'):rec.paid_veps!=null?
      sheet(pair('Pagos confirmados',esc(rec.paid_veps))+pair('Imputados en CCMA',esc(rec.matched_veps??'—'))):'')+
    (sf().jobs.length?stack(h('VEP de Santa Fe')+group(sf().jobs.map(jobItem).join(''))):'')+
    stack(h('Pagos confirmados')+first(paid().map((p,i)=>paymentItem(p,i))))+
    (state.payments.some(p=>p.status!=='PAID')?sheet('<details><summary>Otros VEP informados por ARCA</summary>'+
      state.payments.filter(p=>p.status!=='PAID').map(p=>pair('VEP '+esc(p.number),format(p.amount))).join('')+note('Sin pago confirmado.')+'</details>'):'')
}
function paidDetail(){
  const p=selected, provincial=p.period||p.tax_type==='SANTA_FE_IIBB'
  return title(provincial?'Ingresos Brutos':'Pago de ARCA',monthName(p.period||p.tax_period))+
    sheet(stack(tag('Pago confirmado','good','check')+amount(p.amount)+pair('Fecha',date(p.paid_on))+
      (p.number?pair('VEP',esc(p.number)):'')+pair('Registro',p.period?'Santa Fe':'ARCA · SETI')+
      (p.payment_total?pair('Total de ese pago',format(p.payment_total)):'')+note(esc(p.description||''))))+
    cta(provincial?'iibb':'mono','Ver cuenta corriente','arrow','second')
}
function mono(){
  const m=state.mono, pending=m.pending, rows=m.obligations.filter(x=>Number(x.balance)>0)
  return title('Monotributo','Cuenta corriente de ARCA · CCMA')+sourceAlert('ARCA_CCMA')+
    (pending?warning('Pago confirmado en ARCA',(pending.age_days>7?'El saldo requiere revisión.':'Todavía falta la imputación.')+' No repitas el pago.'):
     +m.processing>0?warning('Saldo en proceso','El débito automático puede estar procesándose.'):
     src('ARCA_CCMA')?.ok&&+m.debtor_total===0?box('Estás al día','Sin saldo deudor informado.','good','check'):'')+
    sheet(pair('Saldo deudor',format(m.debtor_total))+pair('Saldo a favor',format(m.creditor_total))+pair('Fecha de cálculo',date(m.calculated_on)))+
    rows.map(x=>sheet(h(monthName(x.period))+pair('Vencimiento',date(x.due_date))+pair('Capital original',format(x.principal))+
      pair('Capital pendiente',format(x.principal_outstanding))+pair('Intereses',format(x.interest))+pair('Saldo total',format(x.balance)))).join('')+
    group(item('history','wallet','Pagos e imputaciones',m.latest_payment_date?date(m.latest_payment_date)+' · '+format(m.latest_payment_total):'Ver historial','','good')+
      item('agenda','calendar','Vencimientos','','','blue')+item('stats','chart','Categoría y proyección'))+
    (m.timeline?.length?sheet('<details><summary>Evolución del saldo en CCMA</summary>'+m.timeline.map(([d,n])=>pair(date(d),format(n))).join('')+'</details>'):'')+
    note('Última consulta · '+stamp(src('ARCA_CCMA')?.fetched))
}
function iibb(){
  const s=sf(), d=due(), j=recent(), list=s.payments
  const can=state.pay&&src('SANTA_FE_IIBB')?.ok
  return title('Ingresos Brutos','Santa Fe · '+esc(s.regime||'Régimen Simplificado'))+sourceAlert('SANTA_FE_IIBB')+
    (d?sheet(stack(top(h(monthName(d.period)),tag(!src('SANTA_FE_IIBB')?.ok?'Revisar':d.due_date<state.today?'Vencido':'Próximo','warn'))+
      amount(d.amount)+note('Capital · Vencimiento '+date(d.due_date))+
      (j?cta('active','Ver estado del VEP','file'):can?cta('network','Preparar VEP','arrow'):note(state.pay?'Esperá la actualización de Santa Fe.':'Tu cuenta tiene permiso de consulta.')))):
     j?cta('active','Ver estado del VEP','file'):s.complete?box('Sin períodos vencidos pendientes','Según los datos disponibles.','good','check'):'')+
    (s.missing.length?warning('Períodos sin pago identificado',s.missing.map(monthName).join(', ')):'')+
    sheet(pair('Estado',esc(s.status||'Sin dato'))+pair('Categoría',esc(s.category||'—'))+pair('Cuenta',esc(s.account||'—'))+
      pair('Adhesión',date(s.adhesion_date))+pair('Cuota mensual',format(s.monthly_amount)))+
    stack(top(h('Pagos en Santa Fe'),link('history','Ver VEP'))+first(list.slice(0,3).map((p,i)=>paymentItem(p,i,true))))+
    (list.length>3?sheet('<details><summary>Ver los '+list.length+' períodos</summary>'+list.slice(3).map((p,i)=>paymentItem(p,i+3,true)).join('')+'</details>'):'')+
    note('Última consulta · '+stamp(src('SANTA_FE_IIBB')?.fetched))
}
function network(){
  const d=due()
  if(!d)return iibb()
  return title('Preparar VEP','Ingresos Brutos · '+monthName(d.period))+
    sheet(pair('Vencimiento original',date(d.due_date))+pair('Capital',format(d.amount))+pair('Fecha de pago',date(state.today)))+
    stack(h('¿Dónde lo querés recibir?')+group(state.networks.map((n,i)=>item('net:'+i,['bank','wallet','house'][i],
      esc(n.name),['Red Banelco','Home banking','Banca empresas'][i],'','',net===n.id?'sel':'')).join('')))+
    note('Voy a consultar en Santa Fe cuánto corresponde pagar hoy, con intereses. Antes de emitir vas a poder revisar el total.')+
    cta('quote','Consultar importe de hoy','chart')+link('payments','Cancelar')
}
function vep(){
  const j=job, n=state.networks.find(v=>v.id===j.network_id)
  const heading=s=>title(s,'Ingresos Brutos · '+monthName(j.period))
  const terms=pair('Red',esc(j.network_name))+pair('Fecha de pago',date(j.payment_date))
  const details=sheet(pair('Capital',format(j.principal))+pair('Intereses',format(j.interest))+
    pair('Total',format(j.total),'total')+terms+(j.vep_expires_on?pair('Vigencia',date(j.vep_expires_on)):''))
  const official=n?note(esc(n.tip))+link('guide','Ver instrucciones oficiales'):''
  if(j.period_paid&&j.status!=='PAID')return heading('Período pagado')+
    box('Ya figura un pago para este período','No repitas el pago. El comprobante puede corresponder a otra operación.','good','check')+
    (j.pdf?cta('pdfVep','Ver PDF del VEP','file','second'):'')+link('history','Ver historial de pagos')
  if(ongoing(j))return welcome('loader',generating(j)?'Generando el VEP':'Consultando en Santa Fe',monthName(j.period),'spin')+
    note(generating(j)?'Esperá la confirmación. No repitas la operación.':'Estoy verificando el capital y los intereses de hoy. Todavía no se generó el VEP.')+
    (checks>=24?cta('check','Volver a consultar','refresh')+note('Podés salir y volver a ver el estado en Pagos.'):'')+
    (!generating(j)?link('cancelQuote','Cancelar consulta'):link('payments','Volver a pagos'))
  if(j.status==='ERROR')return heading('No se generó el VEP')+
    warning('No pude consultar el total de hoy','La consulta se frenó antes de pedir la emisión.')+
    sheet(terms+pair('Intereses','Sin confirmar'))+
    (state.pay&&due()?.period===j.period&&src('SANTA_FE_IIBB')?.ok?cta('quote','Reintentar consulta','refresh')+link('network','Cambiar red'):link('sources','Ver estado'))+
    (j.stage?sheet('<details><summary>Detalle técnico</summary>'+esc(j.stage)+'</details>'):'')
  if(j.status==='QUOTED'){
    const valid=j.payment_date===state.today&&(!j.vep_expires_on||j.vep_expires_on>=state.today)&&due()?.period===j.period
    return heading('Revisá el VEP')+(j.changed?warning('Cambió el importe','Revisá el nuevo total antes de confirmar.'):'')+
      (j.failed?warning('No pude completar la generación','No envié la emisión. Revisá los datos antes de confirmar otra vez.'):'')+
      details+note('Vencimiento original · '+date(j.obligation_due_date))+
      (valid?'':warning('Cotización vencida','Volvé a consultar el importe actual.'))+
      box('Generar el VEP no debita dinero','Después vas a tener que confirmar el pago en el banco o en ARCA.')+
      (state.pay&&valid&&src('SANTA_FE_IIBB')?.ok?cta('generate','Generar VEP por '+format(j.total),'file'):'')+
      (state.pay?link('changeNet',valid?'Cambiar red':'Volver a cotizar')+link('cancelQuote','Cancelar'):'')+official
  }
  if(j.status==='UNKNOWN'||j.status==='EXPIRED')return heading(j.status==='UNKNOWN'?'Verificando la emisión':'VEP vencido')+
    warning('No voy a generar otro VEP',j.status==='UNKNOWN'?'Estoy buscando el VEP en ARCA. Si lo encuentro te aviso por Telegram.':'Revisá en ARCA o en tu banco si ya se pagó.')+
    details+cta('arca','Consultar en ARCA','arrow')+(state.pay?link('check','Actualizar estado'):'')+link('history','Ver pagos')
  const done=j.status==='PAID'
  return welcome('check',done?'Pago confirmado':'VEP generado',monthName(j.period),'good')+
    sheet(stack(top(tag(done?'Pagado':'Falta pagar',done?'good':'warn'),'<b>VEP '+esc(j.vep_number||'')+'</b>')+amount(j.total)+
      pair('Red',esc(j.network_name))+(j.vep_expires_on?pair('Válido hasta',date(j.vep_expires_on)):note('Consultá la vigencia en ARCA.'))))+
    (done?'':cta('arca','Abrir ARCA para pagar con QR','qr'))+(j.pdf?cta('pdfVep','Ver PDF del VEP','file','second'):note('El comprobante se consulta en ARCA.'))+
    (done?'':official)+link('history','Ver historial de pagos')
}


function chart(){
  const months=Object.entries(state.billing.months), max=Math.max(1,...Object.values(state.billing.months))
  return sheet(stack(top(h(monthName(selectedMonth)),'<b class="barvalue">'+format(state.billing.months[selectedMonth],0)+'</b>')+
    '<div class="bars">'+months.map(([p,n],i)=>'<button type="button" aria-label="'+monthName(p)+' '+format(n)+'" data-go="month:'+i+'" aria-pressed="'+(p===selectedMonth)+'">'+
      (n==null?'?':'<i style="height:'+Math.max(1,Math.round(n/max*73))+'%"></i>')+monthName(p)[0]+'</button>').join('')+'</div>'+
    '<div class="compact">'+b('previous',I('back'),'','Mes anterior')+'<span class="fine center grow">El mes actual sigue abierto.<br>? Sin dato registrado</span>'+
    b('next',I('chevron-right'),'','Mes siguiente')+'</div>'))
}
function stats(){
  const q=state.billing,f=q.forecast
  return title('Mi categoría','Monotributo · '+esc(q.since))+sourceAlert('ARCA_PROFILE')+
    sheet(stack(top('<div>'+sub('Actual')+big(esc(q.category||'—'))+'</div>',I('arrow')+'<div class="align">'+sub('Proyectada')+big(esc(f.category||'—'))+'</div>')+
      (f.category?box(f.category===q.category?'Seguirías en la '+esc(q.category):'Proyección · '+esc(f.category),
        'Revisión de '+monthName(f.review.slice(0,7)),f.category===q.category?'good':'warn','trend'):
        warning('Proyección pendiente',f.missing.length?'Faltan meses cerrados con datos completos.':'Falta información vigente de ARCA.'))+
      link('forecast','Cómo se calcula')))+sourceAlert('ARCA_INVOICES')+
    stack(top(h('Facturación registrada'),link('billing','Ver detalle'))+sheet(big(format(q.total,0))+sub('Últimos 12 meses · '+q.count+' con datos')))+chart()
}
function forecast(){
  const f=state.billing.forecast
  return title('Proyección','Próxima revisión · '+monthName(f.review.slice(0,7)))+
    sheet(pair('Desde',date(f.start))+pair('Hasta',date(f.end))+pair('Meses por cerrar',f.remaining)+
      pair('Acumulado cerrado',format(f.accumulated))+pair('Promedio',format(f.average))+pair('Estimado anual',format(f.estimate),'total')+
      pair('Categoría estimada',esc(f.category||'Pendiente')))+
    (f.missing.length?warning('Faltan meses cerrados',f.missing.map(monthName).join(', ')):'')+
    sheet(stack(h('Cómo se calcula')+note('Al total de los meses cerrados le sumo el promedio de esos meses por cada mes que falta cerrar. El mes en curso sí aparece en la facturación registrada.')+
      note(f.effective?'Topes desde '+date(f.effective)+(f.cached?' · Última tabla guardada':''):'Sin tabla verificada para esta proyección.')))+
    box('Solo una estimación','ARCA también evalúa otros parámetros. La app no hace recategorizaciones.')+cta('billing','Ver facturación','chart','second')
}
function billing(){
  const q=state.billing
  return title('Facturación','Últimos 12 meses, incluido el mes en curso')+sourceAlert('ARCA_INVOICES')+
    sheet(pair('Total registrado',format(q.total),'total')+pair('Promedio mensual',format(q.average))+pair('Meses con datos',q.count+' de 12'))+
    chart()+stack(h(monthName(selectedMonth))+first(monthBills.map((v,i)=>billRow(v,i,'monthBill')),'No hay comprobantes individuales guardados para este mes.'))+
    (monthMore?link('moreMonth','Ver más facturas'):'')+note('El mes actual incluye las facturas guardadas por el bot. Los totales importados pueden no tener detalle individual.')+link('forecast','Ver proyección')
}
const billRow=(v,i,prefix='bill')=>item(prefix+':'+i,'',esc(v.receiver_name),date(v.issue_date)+' · C '+esc(billNumber(v)),format(v.total))
function bills(){
  if(!state.invoices)return title('Facturas')+box('Sin configurar','El servicio de comprobantes no está habilitado.')
  return top(title('Facturas','Factura C'+(state.pos?' · Punto de venta '+num(state.pos,5):'')),state.emit?link('clients','Clientes'):'')+
    (state.emit?cta('choose','Nueva factura','plus'):box('Solo consulta','Podés ver y descargar comprobantes.'))+
    (drafts.length?stack(h('Pendientes')+group(drafts.map((v,i)=>item(v.status==='DRAFT'?'draft:'+i:'pendingBill','file',
      v.status==='DRAFT'?'Continuar borrador':'Emisión sin confirmar',esc(v.receiver_name),format(v.total),'warn')).join(''))):'')+
    stack(h('Emitidas')+first(receipts.map((v,i)=>billRow(v,i)),'Todavía no hay facturas guardadas.'))+
    (more?link('older','Ver 3 anteriores'):'')+(state.emit?cta('client','Nuevo cliente','user','second'):'')
}
function customer(v){
  return sheet(stack(top(ic('house','blue'),'<span class="grow"><h3>'+esc(v.receiver_name)+'</h3>'+sub('CUIT '+esc(v.cuit))+'</span>')+
    '<p>'+esc(v.description)+'</p>'+pair('Período',date(v.service_from)+' al '+date(v.service_to))+
    pair('Vencimiento',date(v.due_date))+pair('Condición',esc(v.sale_condition))+pair('Total',format(v.total),'total')))
}
function invoice(){
  return title('Factura C',esc(billNumber(current))+' · '+date(current.issue_date))+customer(current)+
    sheet(pair('CAE',esc(current.cae))+pair('Vencimiento del CAE',date(current.cae_expiry))+pair('Estado',tag('Autorizada','good')))+
    cta('pdfBill','Ver PDF original','file')+(state.emit?cta('repeat','Repetir como borrador','files','second'):'')+link('bills','Todas las facturas')
}
function choose(){
  return title(page==='clients'?'Clientes':'Nueva Factura C','Elegí un cliente para completar el borrador.')+
    first(templateList.map((v,i)=>item('use:'+i,'house',esc(v.name),esc(v.description),format(v.total,0),['','blue','good'][i%3])),
      'Agregá tu primer cliente para crear una plantilla.')+cta('client','Nuevo cliente','user','second')+
    (draft?link('edit','Seguir con el borrador'):'')
}
const field=(key,label,value='',type='text',params='')=>'<label class="field">'+label+'<input name="'+key+'" type="'+type+'" value="'+esc(value)+'" autocomplete="off" '+params+'></label>'
const cuitField=()=>field('cuit','CUIT','','text','inputmode="numeric" maxlength="16" placeholder="11 dígitos"')
const serviceFields=v=>'<label class="field">Descripción del servicio<textarea name="description" maxlength="500" rows="2">'+esc(v?.description||'')+'</textarea></label>'+
  field('total','Importe en pesos',String(v?.total||'').replace('.',','),'text','inputmode="decimal" placeholder="Sin separador de miles"')
function newClient(){
  return title('Nuevo cliente','Plantilla para futuras facturas')+(client?
    box(esc(client.name),'CUIT '+esc(client.cuit),'good','check')+link('client','Cambiar CUIT')+
    sheet(stack(serviceFields()))+cta('saveClient','Guardar y crear borrador','plus'):
    sheet(cuitField())+cta('lookup','Verificar CUIT en ARCA','shield'))+link('back','Cancelar')
}
function edit(){
  return title('Borrador de Factura C','Todavía no se emitió en ARCA')+
    group(item('choose','house',esc(draft.receiver_name),'CUIT '+esc(draft.cuit),'Cambiar','blue'))+
    sheet(stack(serviceFields(draft)+'<div class="duo dates">'+field('service_from','Desde',draft.service_from,'date')+
      field('service_to','Hasta',draft.service_to,'date')+'</div>'+field('due_date','Vencimiento de pago',draft.due_date,'date')))+
    cta('review','Revisar factura','arrow')+link('discard','Cancelar borrador')
}
function review(){
  return title('Revisá la factura','Factura C · Emisión '+date(draft.issue_date))+customer(draft)+
    (draft.duplicate?warning('Ya existe esa factura','Coinciden el cliente, el período y el importe. Bloqueé una segunda emisión.'):
      '<label class="ack"><input type="checkbox" id="ack">Confirmo que no emití esta factura por Comprobantes en Línea.</label>'+
      note('La emisión en ARCA es irreversible.')+'<button type="button" class="action" data-go="issue" disabled>'+I('file')+'Emitir Factura C</button>')+
    cta('edit','Editar borrador','file','second')+link('discard','Cancelar')
}
function issuedBill(){
  return welcome('check','Factura emitida','Factura C '+esc(billNumber(current)),'good')+
    sheet(pair('Cliente',esc(current.receiver_name))+pair('CAE',esc(current.cae))+pair('Total',format(current.total),'total'))+
    (current.sent?note('Te envié el original por Telegram.'):warning('No pude entregar el PDF','La factura ya se emitió. Podés volver a pedir el original.'))+
    cta('pdfBill','Ver PDF original','file')+cta('bills','Ir a mis facturas','files','second')
}
function pdf(){
  const bill=doc.kind==='invoice'
  const summary=bill?customer(current)+sheet(pair('CAE',esc(current.cae))+pair('Vencimiento del CAE',date(current.cae_expiry))):
    sheet(pair('VEP',esc(job.vep_number))+pair('Período',monthName(job.period))+
    pair('Red',esc(job.network_name))+pair('Vigencia',date(job.vep_expires_on))+pair('Total',format(job.total),'total'))
  return title('Vista previa',bill?'Factura C · '+esc(billNumber(current)):'VEP de Santa Fe')+summary+
    cta('send','Recibir PDF en Telegram','send')+
    '<a class="action second" download="'+(bill?'Factura-C':'VEP-IIBB')+'.pdf" href="'+blob+'">Descargar PDF original</a>'+
    (navigator.pdfViewerEnabled?'<details class="doc"><summary>Mostrar PDF original</summary><iframe title="PDF oficial" src="'+blob+'"></iframe></details>':'')+
    link('back','Volver al detalle')
}
function inbox(){
  return title('Bandeja de ARCA','Domicilio Fiscal Electrónico · Últimos 30 días')+sourceAlert('ARCA_DFE')+
    first(state.messages.map((m,i)=>item('message:'+i,'mail',esc(m.subject||'Sin asunto'),esc(m.publisher||'ARCA')+' · '+date(m.published_at)+(m.has_attachment?' · Con adjunto':''),tag('Sin leer'),'blue')),
      src('ARCA_DFE')?.ok?'No tenés comunicaciones sin leer.':'Sin comunicaciones disponibles.')+
    note('Acá ves el asunto, la fecha y el remitente. La consulta no abre la comunicación ni cambia su estado en ARCA.')
}
function message(){
  const m=selectedMessage
  return title(esc(m.subject||'Sin asunto'),'Domicilio Fiscal Electrónico')+
    sheet(pair('Remitente',esc(m.publisher||'ARCA'))+pair('Publicación',date(m.published_at))+pair('Estado',tag('Sin leer'))+pair('Adjunto',m.has_attachment?'Sí':'No'))+
    note('Para leer el contenido, iniciá sesión en ARCA y entrá al Domicilio Fiscal Electrónico.')+cta('dfe','Ingresar a ARCA','arrow')+link('back','Volver a la bandeja')
}
function events(){
  const rows=[]
  if(due()||recent())rows.push(item('iibb','calendar','Revisá Ingresos Brutos','Santa Fe','','warn'))
  if(state.mono.pending||+state.mono.overdue>0)rows.push(item('mono','shield','Revisá Monotributo'))
  if(state.messages.length)rows.push(item('inbox','mail','Mensajes sin leer','Domicilio Fiscal Electrónico',state.messages.length,'blue'))
  if(Object.values(state.sources).some(s=>!s.ok))rows.push(item('sources','refresh','Fuentes para revisar'))
  if(paid().length)rows.push(item('paid:0','check','Último pago confirmado',date(paid()[0].paid_on),format(paid()[0].amount),'good'))
  if(state.billing.forecast.category&&state.billing.category!==state.billing.forecast.category)rows.push(item('stats','trend','Revisá tu categoría'))
  return title('Avisos','Actividad de tu cuenta')+first(rows,'Sin novedades por ahora.')+
    (state.reminders?sheet(stack(h('Recordatorios automáticos')+note('Te aviso antes de cada vencimiento y el mismo día.')+
      '<div class="row" style="flex-wrap:wrap">'+['14 días','7 días','3 días','1 día','Hoy'].map(t=>tag(t)).join('')+'</div>'+
      note('También recibís cambios de categoría, confirmaciones de pago y avisos si una fuente deja de actualizarse.'))):note('Los avisos automáticos están deshabilitados.'))+
    cta('close','Volver a Telegram','send','second')
}
function me(){
  return title('Mi cuenta','Perfil y acceso')+sheet('<div class="row">'+ic('user')+'<div class="grow"><h3>'+esc(state.name||'Mi perfil')+'</h3>'+sub('CUIT '+esc(state.cuit))+'</div>'+tag('Vinculada','good')+'</div>')+
    group(item('sources','refresh','Estado de las fuentes')+(state.setup?item('access','lock',state.portal?'Actualizar acceso de ARCA':'Completar acceso','Formulario privado'):'')+
    item('events','bell','Avisos de Telegram','Pagos y recordatorios','','blue')+item('inbox','mail','Bandeja de ARCA',state.messages.length+' sin leer','','good'))+
    group(item('security','shield','Seguridad',hasKeys()?'Passkeys activas':'Activar passkey','',hasKeys()?'good':'warn')+
      item('help','info','Ayuda y permisos')+item('disconnect','exit','Desconectar cuenta','','','bad'))
}
let authorization, privateURL
const hasKeys=()=>state.security.keys.length>0
function security(){
  const {keys,enrollment}=state.security
  return title('Seguridad','Passkeys de Simple ARCA')+
    (hasKeys()?box('Verificación activa','Cada operación sensible requiere tu passkey.','good','shield'):
      warning('Activá tu primera passkey','Podés consultar y preparar borradores. Para emitir, generar un VEP o desconectar tu cuenta necesitás una passkey.'))+
    (keys.length?stack(h('Tus passkeys')+keys.map(k=>sheet(
      top(h(esc(k.name)),ic('lock','good'))+pair('Alta',stamp(k.added))+
      pair('Último uso',k.used?stamp(k.used):'Sin uso')+
      (keys.length>1?link('revoke:'+k.id,'Revocar esta passkey'):''))).join('')):'')+
    (enrollment?cta(hasKeys()?'add_key':'enroll',hasKeys()?'Agregar otra passkey':'Activar passkey','plus')+
      (hasKeys()?link('recovery','Perdí el acceso a mis passkeys'):''):
      warning('Alta privada no disponible','Revisá la configuración de Tailscale en Winston.'))+
    note('Para el alta o la recuperación conectate a Tailscale. Una passkey puede estar sincronizada entre varios dispositivos. Simple ARCA no recibe tu cara, huella ni PIN.')+
    link('reloadKeys','Actualizar estado')
}
function recovery(){
  return title('Recuperar acceso','Solo por Tailscale')+
    warning('Vas a reemplazar todas tus passkeys','Las anteriores siguen funcionando hasta que termines de registrar la nueva.')+
    cta('recover','Iniciar recuperación','lock','danger')+link('back','Cancelar')
}
function keySetup(){
  return welcome('lock','Registro privado','Conectate a Tailscale desde este dispositivo.')+
    sheet(stack(h('1. Autorizá el alta en Winston')+note('El enlace privado vence en cinco minutos. No lo compartas.')+
      h('2. Creá tu passkey en '+esc(location.hostname))+note('Seguí en el mismo navegador. Usá Face ID, tu huella o el desbloqueo del dispositivo.')+
      h('3. Volvé a Telegram')+note('Actualizá el estado para ver tu nueva passkey.')))+
    cta('openPrivate','Abrir enlace privado','lock')+link('reloadKeys','Ya registré mi passkey')
}
function authorize(){
  return title('Confirmá con tu passkey','Autorización de un solo uso')+
    sheet('<p>'+esc(authorization.summary)+'</p>')+
    note('Al confirmar en el navegador autorizás esta operación. Tenés 60 segundos para verificar los datos, confirmar y volver a Telegram.')+
    cta('openKey','Verificar en el navegador','lock')+link('checkKey','Ya confirmé')+link('back','Cancelar')
}
async function protect(action,args={}){
  if(!hasKeys())return go('security')
  const prompt=await api(action,args)
  if(!prompt.approval)throw Error('No pude iniciar la verificación.')
  authorization={action,args,...prompt,deadline:Date.now()+prompt.ttl*1000}
  go('authorize')
}
async function afterKey(){
  const {action,args,approval}=authorization
  clearTimeout(timer)
  const {status}=await api('approval_status',{approval})
  if(status==='VERIFY'&&Date.now()<authorization.deadline){
    timer=setTimeout(()=>run('checkKey'),1800)
    return
  }
  authorization=null
  if(status!=='APPROVED')return to('keyExpired')
  view.innerHTML=welcome('loader','Procesando','Esperá la confirmación. No repitas la operación.','spin')
  try{
    const result=await api(action,{...args,approval})
    if(action==='issue'){
      current=result
      draft=null
      to('issuedBill')
      return refresh()
    }
    if(action==='generate'){
      checks=0
      return await showJob(result,true)
    }
    if(action==='add_key'){
      privateURL=result.private_url
      return go('keySetup',true)
    }
    await refresh()
    if(action==='disconnect')setupURL=null
    to(action==='disconnect'?'connect':'security')
  }catch(e){
    if(page!=='denied')to('keyError')
    throw e
  }
}
const sourceLinks={ARCA_CCMA:'mono',ARCA_SETI:'history',ARCA_PROFILE:'stats',ARCA_INVOICES:'billing',SANTA_FE_IIBB:'iibb',ARCA_DFE:'inbox'}
function sources(){
  return title('Estado de las fuentes','Horarios de Argentina · ART')+
    first(Object.entries(state.sources).map(([k,s])=>item('src:'+k,s.ok?'check':'alert',esc(s.name),stamp(s.fetched),status(k),s.ok?'good':'warn')),'Sin fuentes configuradas.')+
    link('refresh',I('refresh')+'Actualizar estado')
}
function source(){
  const k=selectedSource,s=src(k)
  return title(esc(s.name),'Estado de la conexión')+box(status(k),esc(s.text),s.ok?'good':'warn',s.ok?'check':'alert')+
    sheet(pair('Último intento',stamp(s.attempt))+pair('Último dato válido',stamp(s.fetched))+
      (s.next?pair('Próxima consulta estimada',stamp(s.next)):'')+'<details><summary>Detalle técnico</summary>'+esc(k)+' · '+esc(s.condition)+'</details>')+
    (state.setup&&state.connected&&['AUTH_REQUIRED','CREDENTIALS_REJECTED'].includes(s.condition)?cta('access','Revisar acceso','lock'):'')+
    cta(state.connected?sourceLinks[k]:'connect',state.connected?'Ver información':'Conectar ARCA','arrow','second')
}
function connect(){
  return welcome('bank','Conectá tu cuenta','Accedé a tus pagos, facturas y avisos de ARCA.')+
    sheet(stack(h('Verificar CUIT')+cuitField()+note('La clave fiscal se carga solo en el formulario privado.')))+
    cta('verify','Verificar CUIT','shield')+group(item('security','lock','Seguridad','Mis passkeys')+
      item('help','info','Ayuda')+item('sources','refresh','Estado de las fuentes'))+
    (state.pending?link('disconnect','Desvincular CUIT pendiente'):'')
}
function access(){
  return title('Acceso privado','Conexión con ARCA')+
    sheet(stack(h('Conectate a Tailscale')+note('El formulario se abre en tu navegador y vence a los diez minutos. Solo se puede usar una vez.')+
      note('Ingresá la clave fiscal únicamente en el formulario privado. Nunca la escribas en Telegram.')))+
    (setupURL?cta('openSetup','Abrir formulario privado','lock')+link('setup','Generar otro enlace'):cta('setup','Preparar enlace privado','lock'))+
    link('refresh','Ya completé el acceso')
}
function help(){
  return title('Ayuda y permisos','Funciones disponibles para tu cuenta')+
    (state.connected?sheet(pair('Factura C',state.emit?'Emisión y consulta':'Solo consulta')+pair('VEP Santa Fe',state.pay?'Generación y consulta':'Solo consulta')):box('Falta vincular tu CUIT','Verificá tu cuenta para habilitar las consultas.'))+
    sheet([['¿Cómo pago Ingresos Brutos?','En Pagos elegí Ingresos Brutos, seleccioná la red y revisá el total. Para pagar, confirmá en el banco o en ARCA.'],
      ['Ya pagué y todavía veo saldo','Si ARCA confirmó el pago, no lo repitas. La cuenta puede demorar en actualizarse.'],
      ['¿Cómo repito una factura?','Abrí una factura y tocá Repetir como borrador. Podés editarla antes de emitir.'],
      ['¿Qué se guarda al desconectar?','Se detienen las consultas y se conservan las facturas y el acceso cifrado.'],
      ['¿Qué queda fuera?','No se hacen débitos, declaraciones juradas, recategorizaciones ni notas de crédito.']].map(([q,a])=>'<details><summary>'+q+'</summary><p>'+a+'</p></details>').join(''))+
    link(state.connected?'me':'connect',state.connected?'Mi cuenta':'Conectar cuenta')
}


const screens={
  home,payments,agenda,dueDetail,history,paidDetail,mono,iibb,network,vep,stats,billing,forecast,bills,
  choose,clients:choose,client:newClient,edit,review,invoice,issuedBill,pdf,inbox,message,events,me,
  sources,source,connect,access,help,security,recovery,keySetup,authorize,
  keyExpired:()=>warning('La autorización venció o se canceló','Volvé a revisar la operación para autorizarla.')+cta('home','Volver al inicio','house'),
  keyError:()=>warning('Revisá el estado antes de continuar','Si estabas emitiendo un comprobante, revisá el historial antes de volver a intentar.')+cta('home','Actualizar inicio','refresh'),
  loading:()=>welcome('loader','Simple ARCA','Validando tu acceso desde Telegram…','spin'),
  denied:()=>welcome('lock','Acceso privado','Abrí Simple ARCA desde el botón del chat autorizado.')+link('retry','Volver a intentar'),
  unavailable:()=>welcome('alert','No pude cargar tu cuenta','Revisá la conexión y volvé a intentar.','warn')+cta('retry','Reintentar','refresh'),
  linked:()=>welcome('check','CUIT verificado','Ya podés consultar tu cuenta.','good')+cta('home','Ir al inicio'),
  pendingBill:()=>warning('Emisión sin confirmar','Revisá los comprobantes en ARCA antes de emitir otra factura.')+cta('dfe','Ingresar a ARCA','arrow')+link('bills','Volver a facturas'),
  disconnect:()=>title('¿Desconectar la cuenta?')+warning('Se frenan las consultas y los avisos','Las facturas y el acceso cifrado se conservan para cuando vuelvas a conectar la cuenta.')+cta('unlink','Desconectar cuenta','exit','danger')+link('back','Mantener conectada'),
  menu:()=>title('Simple ARCA')+group(item('refresh','refresh','Actualizar resumen')+item('events','bell','Avisos de Telegram')+item('sources','shield','Estado de las fuentes')+item('help','info','Ayuda y permisos')+item('close','send','Volver al chat'))
}
function render(){
  clearTimeout(timer)
  const first=sections.some(([p])=>p===page)||['loading','denied','unavailable','connect','linked'].includes(page)
  header.innerHTML=b(first?'close':'back',first?'Cerrar':I('back')+'Atrás')+
    '<div><b>Simple ARCA</b><small>mini app</small></div>'+(state&&page!=='authorize'?b(state.connected?'menu':'help',I('more'),'','Más opciones'):'<span></span>')
  view.innerHTML=screens[page]()
  const active=['iibb','mono','history','agenda','vep','network','paidDetail','dueDetail','payments'].includes(page)||page==='pdf'&&doc.kind==='vep'?'payments':
    ['invoice','client','clients','edit','review','bills','issuedBill','choose','pdf','pendingBill'].includes(page)?'bills':
    ['stats','billing','forecast'].includes(page)?'stats':page==='home'?'home':'me'
  nav.hidden=!state?.connected||page==='linked'||page==='authorize'
  nav.innerHTML=nav.hidden?'':sections.map(([p,i,s])=>'<button type="button" data-go="'+p+'" '+(p===active?'aria-current="page"':'')+'>'+I(i)+s+'</button>').join('')
  if(tg?.isVersionAtLeast?.('6.1'))first?tg.BackButton.hide():tg.BackButton.show()
  if(page==='vep'&&ongoing(job)&&checks<24)timer=setTimeout(()=>run('poll'),2500)
}
function go(p,replace=false){
  if(page==='pdf'&&blob){URL.revokeObjectURL(blob);blob=null}
  if(!replace&&p!==page)trail.push(page)
  page=p
  render()
  window.scrollTo(0,0)
}
function to(p){trail=[];go(p,true)}
async function loadBills(month=false,append=false){
  let list=month?monthBills:receipts
  if(!append)list=[]
  const result=await api('invoices',{offset:list.length,month:month?selectedMonth:''})
  if(month){monthBills=list.concat(result.items);monthMore=result.more}
  else{receipts=list.concat(result.items);more=result.more;drafts=result.drafts}
}
async function visit(p,replace=false){
  if(!state.connected&&!['connect','help','disconnect','sources','source','security','recovery','keySetup'].includes(p))p='connect'
  if(['choose','clients','client','edit','review'].includes(p)&&!state.emit)p='bills'
  if(p==='bills'&&state.invoices)await loadBills()
  if(p==='billing'&&state.invoices)await loadBills(true)
  if(p==='choose'||p==='clients')templateList=(await api('templates')).items
  if(p==='client')client=null
  if(p==='events')seen=true
  if(p==='access'&&!state.setup)p='me'
  if(sections.some(([key])=>key===p)||p==='connect')to(p)
  else go(p,replace)
}
async function back(){
  if(!state)return tg?.close()
  if(page==='authorize'&&authorization){
    clearTimeout(timer)
    await api('approval_cancel',{approval:authorization.approval})
    authorization=null
  }
  let last=trail.pop()
  while(['loading','pdf','review','menu'].includes(last)||last==='edit'&&!draft)last=trail.pop()
  await visit(last||(state.connected?'home':'connect'),true)
}
function openLink(url){
  if(!url)throw Error('El enlace no está disponible.')
  tg.openLink(url)
}
function values(){return Object.fromEntries(Array.from(view.querySelectorAll('[name]'),el=>[el.name,el.value.trim()]))}
async function setMonth(index){
  const months=Object.keys(state.billing.months)
  selectedMonth=months[(index+months.length)%months.length]
  if(page==='billing'&&state.invoices)await loadBills(true)
  render()
}
async function showJob(result,replace=false){
  if(!ongoing(result))await refresh()
  if(!state.connected)return to('connect')
  job=ongoing(result)?result:sf().jobs.find(j=>j.id===result.id)||result
  net=job.network_id
  if(job.status==='QUOTED'&&job.payment_date!==state.today)checks=24
  go('vep',replace)
}
async function act(action){
  const [a,key]=action.split(':'), i=Number(key)
  if(a==='enroll'||a==='recover'){
    privateURL=(await api(a,{confirm:a==='recover'})).private_url
    return go('keySetup',a==='recover')
  }
  if(a==='openPrivate')return openLink(privateURL)
  if(a==='reloadKeys'){
    await refresh()
    privateURL=null
    return to('security')
  }
  if(a==='revoke')return protect(a,{id:i})
  if(a==='add_key')return protect(a)
  if(a==='openKey'){
    if(Date.now()>=authorization.deadline)return to('keyExpired')
    openLink(location.origin+'/passkey#'+authorization.approval)
    clearTimeout(timer)
    timer=setTimeout(()=>run('checkKey'),1800)
    return
  }
  if(a==='checkKey'&&page==='authorize'&&authorization){
    if(document.hidden)return
    return afterKey()
  }
  if(a==='close')return tg?.close()
  if(a==='retry')return init()
  if(a==='back')return back()
  if(a==='refresh'||a==='home'){
    await refresh()
    return visit(page==='sources'&&a==='refresh'?'sources':'home',true)
  }
  if(a==='src'){selectedSource=key;return go('source')}
  if(a==='message'){selectedMessage=state.messages[i];return go('message')}
  if(a==='due'){selectedDue=state.agenda[i];return go('dueDetail')}
  if(a==='paid'||a==='local'){selected=(a==='paid'?paid():sf().payments)[i];return go('paidDetail')}
  if(a==='net'){net=state.networks[i].id;return render()}
  if(a==='job'||a==='active'){
    const j=a==='job'?sf().jobs[i]:recent()
    checks=0
    if(!j)return go('network')
    return showJob(state.pay?await api('poll',{id:j.id}):j)
  }
  if(a==='quote'){
    checks=0
    const result=await api('quote',{period:due().period,network:net})
    return showJob(result,true)
  }
  if(a==='generate'){
    return protect('generate',{period:job.period,id:job.id,version:job.version,confirm:true})
  }
  if(a==='check'||a==='poll'){
    if(a==='check')checks=0
    else checks++
    const result=await api('poll',{id:job.id})
    if(ongoing(result)&&checks<24){job=result;render();return}
    return showJob(result,true)
  }
  if(a==='cancelQuote'||a==='changeNet'){
    const network=job.network_id
    await api('cancel_quote',{id:job.id})
    await refresh()
    net=network
    if(!state.connected)return to('connect')
    return a==='changeNet'&&due()?to('network'):to('payments')
  }
  if(a==='guide')return openLink(state.networks.find(n=>n.id===job.network_id)?.help)
  if(a==='arca')return openLink(state.arca)
  if(a==='dfe')return openLink('https://auth.afip.gov.ar/contribuyente_/login.xhtml')
  if(a==='month')return setMonth(i)
  if(a==='previous'||a==='next')return setMonth(Object.keys(state.billing.months).indexOf(selectedMonth)+(a==='next'?1:-1))
  if(a==='older'||a==='moreMonth'){await loadBills(a==='moreMonth',true);return render()}
  if(a==='bill'||a==='monthBill'){current=(a==='bill'?receipts:monthBills)[i];return go('invoice')}
  if(a==='pdfVep'||a==='pdfBill'){
    doc=a==='pdfBill'?{id:current.id,kind:'invoice'}:{id:job.id,kind:'vep'}
    blob=URL.createObjectURL(await api('pdf',doc))
    return go('pdf')
  }
  if(a==='send'){
    await api('send',doc)
    view.innerHTML=welcome('check','Te envié el PDF','Ya está en tu chat de Telegram.','good')+cta('close','Volver al chat','send')+link('back','Volver al detalle')
    return
  }
  if(a==='lookup'){client=await api('lookup',values());return render()}
  if(a==='use'||a==='repeat'||a==='saveClient'){
    const request=a==='use'?api('template',{id:templateList[i].id}):a==='repeat'?api('repeat',{id:current.id}):api('new_client',{id:client.id,...values()})
    draft=await request
    return go('edit',a==='saveClient')
  }
  if(a==='draft'){draft=drafts[i];return go('edit')}
  if(a==='review'){draft=await api('review',{id:draft.id,...values()});return go('review')}
  if(a==='edit'&&page==='review')return back()
  if(a==='discard'){await api('discard',{id:draft.id});draft=null;return visit('bills')}
  if(a==='issue'){
    if(!view.querySelector('#ack')?.checked)return
    return protect('issue',{id:draft.id,revision:draft.revision,confirm:true})
  }
  if(a==='verify'){
    setupURL=(await api('connect',values())).url
    await refresh()
    return to(setupURL?'access':state.connected?'linked':'connect')
  }
  if(a==='setup'){setupURL=(await api('access')).url;return render()}
  if(a==='openSetup')return openLink(setupURL)
  if(a==='unlink')return protect('disconnect',{confirm:true})
  if(Object.hasOwn(screens,a))return visit(a)
}
async function run(action,button){
  if(loading)return
  loading=true
  notice.hidden=true
  if(button){button.disabled=true;button.setAttribute('aria-busy','true')}
  try {await act(action)}
  catch(e){
    if(action==='poll'&&page==='vep'){checks=24;render()}
    error(e instanceof TypeError?'No pude actualizar los datos. Revisá tu conexión y el estado de la operación.':e.message)
  }finally{
    loading=false
    if(button){button.disabled=false;button.removeAttribute('aria-busy')}
  }
}
root.addEventListener('click',e=>{
  const el=e.target.closest('button[data-go]')
  if(el&&!el.disabled)run(el.dataset.go,el)
})
view.addEventListener('change',e=>{
  if(e.target.id==='ack')view.querySelector('[data-go="issue"]').disabled=!e.target.checked
})
view.addEventListener('input',e=>{
  if(page==='edit'&&draft&&e.target.name)draft[e.target.name]=e.target.value
})
function theme(){
  document.documentElement.style.colorScheme=tg?.colorScheme||'light dark'
  if(tg?.isVersionAtLeast?.('6.9')){
    tg.setBackgroundColor(tg.colorScheme==='dark'?'#101827':'#f2f4fa')
  }
}
async function init(){
  try{
    if(!tg?.initData)return to('denied')
    await refresh()
    const initial=new URLSearchParams(location.search).get('view')
    const allowed=['sources','payments','agenda','mono','iibb','history','stats','billing','inbox','bills','choose','client','access','me','help','events']
    await visit(allowed.includes(initial)?initial:'home',true)
  }catch(e){
    if(page!=='denied')to('unavailable')
  }
}
tg?.ready()
tg?.expand()
tg?.onEvent('themeChanged',theme)
function resumeKey(){
  if(!document.hidden&&page==='authorize'&&authorization)run('checkKey')
}
document.addEventListener('visibilitychange',resumeKey)
tg?.onEvent('activated',resumeKey)
if(tg?.isVersionAtLeast?.('6.1'))tg.BackButton.onClick(()=>run('back'))
theme()
init()
})()


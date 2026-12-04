import { useEffect, useState } from 'react';
import { api } from './api';
import RollingPlanCenter from './RollingPlanCenter';
import ProductTools from './ProductTools';

type Constraints={confirmed:boolean;legacy_reviewed:boolean;allergy_status:'unknown'|'known';allergen_ids:string[];dietary_ids:string[];forbidden_action_ids:string[];equipment_ids:string[];equipment_known:boolean;experience_confirmed:boolean;preference_ids:string[];medical_status:'unknown'};
const emptyConstraints:Constraints={confirmed:false,legacy_reviewed:false,allergy_status:'unknown',allergen_ids:[],dietary_ids:[],forbidden_action_ids:[],equipment_ids:[],equipment_known:false,experience_confirmed:false,preference_ids:[],medical_status:'unknown'};
type Choice={slot_id:string;catalog_id:string;action_type:string;ingredient_id:string|null;reason_code:string;rationale:string;evidence_ids:string[]};
type Catalog={items:Record<string,{title:string;action_type:string;topic:string}>;ingredients:Record<string,string>;reasons:Record<string,string>};
type Profile = {
  version: number; adult_confirmed: boolean; general_lifestyle_confirmed: boolean;
  available_minutes: number[]; experience: string; training_types: string[];
  equipment: string; setting: string; activity_preferences: string; excluded_movements: string;
  diet_preferences: string; allergies: string | null; dietary_restrictions: string;
  baseline: string | null; constraints: string;
  structured_constraints?:Constraints;
};
type Item = {kind: string; title: string; instruction: string; minutes: number; evidence_ids: string[]; support: string; principle?:string|null};
type Draft = {title: string; applicability: string; days: {day: number; items: Item[]}[]; weekly_outline: string[]; uncertainties: string[];contract_version?:string;selections?:Choice[];review?:{review_issues:{path:string;rule:string}[];scientific_review:string}};
type Execution = {day: number; status: string; version: number; actual_minutes: number | null; note: string};
type Plan = {id: string; status: string; version: number; published_version: number | null; stale: boolean; synthetic: boolean;
  generation_provider?: string;
  attempts?: {status:string;errors:{path:string;rule:string}[]}[];
  goal?:{start_date:string};
  draft: Draft | null; execution: Execution[]; versions: {version: number; draft: Draft | null}[];
  reviews: {counts: Record<string, number>; unrecorded: number; feedback: string; note: string; planned_minutes?:number; observed_minutes?:number; reported_reasons?:string[]}[]; error_code: string | null};
type Evidence = {id: string; title: string; url: string; text: string; content_scope: string; review_status: string; pmid?: string; doi?: string; year?: string; section: string};
const initial: Profile = {version:0,adult_confirmed:false,general_lifestyle_confirmed:false,available_minutes:[20,20,0,20,20,20,0],
  experience:'beginner',training_types:[],equipment:'',setting:'',activity_preferences:'',excluded_movements:'',diet_preferences:'',
  allergies:null,dietary_restrictions:'',baseline:null,constraints:''};
const statuses: Record<string,string> = {running:'正在生成',needs_review:'待复核 · 暂不可批准',awaiting_approval:'待审批',published:'已批准 · 执行中',paused:'已暂停',failed:'失败 · 可恢复',needs_information:'资料不足 · 待补充',cancelled:'已取消',rejected:'已拒绝'};
const request = <T,>(path:string, body:unknown, method='POST') => api<T>('/planning'+path,{method,body:JSON.stringify(body)});
function calendarDay(start:string|undefined,day:number){if(!start)return '';const d=new Date(start+'T12:00:00');d.setDate(d.getDate()+day-1);const value=d.toLocaleDateString('en-CA');return value+(value===new Date().toLocaleDateString('en-CA')?' · 今天':'');}

export default function PlanCenter({rollingEnabled=false,productEnabled=false,initialPlanId}:{rollingEnabled?:boolean;productEnabled?:boolean;initialPlanId?:string}) {
  const [historyMode,setHistoryMode]=useState(false);
  return rollingEnabled&&!historyMode ? <>{productEnabled&&<ProductTools/>}<RollingPlanCenter productEnabled={productEnabled} initialPlanId={initialPlanId} onHistory={()=>setHistoryMode(true)}/></> : <>
    {rollingEnabled&&<button onClick={()=>setHistoryMode(false)}>返回滚动七日计划</button>}
    <LegacyPlanCenter/>
  </>;
}

export function LegacyPlanCenter() {
  const [profile,setProfile]=useState<Profile>(initial),[plans,setPlans]=useState<Plan[]>([]),[selected,setSelected]=useState<Plan|null>(null);
  const [draft,setDraft]=useState<Draft|null>(null),[sources,setSources]=useState<Evidence[]>([]);
  const [catalog,setCatalog]=useState<Catalog>({items:{},ingredients:{},reasons:{}});
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [title,setTitle]=useState('建立规律活动与饮食习惯'),[weeks,setWeeks]=useState(1),[focus,setFocus]=useState('general');
  const [date,setDate]=useState(new Date().toLocaleDateString('en-CA')),[reviewed,setReviewed]=useState(false),[feedback,setFeedback]=useState('');
  const [query,setQuery]=useState('resistance training systematic review'),[logs,setLogs]=useState<{date:string;kind:string;content:string;version:number}[]>([]);
  const [logKind,setLogKind]=useState('training'),[logText,setLogText]=useState('');
  function choose(p:Plan){setSelected(p);setDraft(p.draft ? structuredClone(p.draft):null);setReviewed(false);}
  async function load(){
    const [p,list,e,l]=await Promise.all([api<Profile|null>('/planning/profile'),api<Plan[]>('/planning/plans'),api<Evidence[]>('/planning/evidence'),api<typeof logs>('/planning/logs')]);
    if(p)setProfile(p);setPlans(list);setSources(e);setLogs(l);
    if(selected){const current=list.find(p=>p.id===selected.id);if(current)choose(current);}
  }
  useEffect(()=>{load().catch(e=>setError(e.message));},[]);
  useEffect(()=>{api<Catalog>('/planning/catalog').then(c=>{if(c.items)setCatalog(c);}).catch(()=>{});},[]);
  async function act(fn:()=>Promise<void>){setBusy(true);setError('');setNotice('');try{await fn();}catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}}
  function updateItem(day:number,index:number,field:'title'|'instruction'|'minutes',value:string|number){
    if(!draft)return;const next=structuredClone(draft);Object.assign(next.days[day].items[index],{[field]:value});setDraft(next);setReviewed(false);
  }
  async function decision(action:string){
    if(!selected)return;
    const p=await request<Plan>(`/plans/${selected.id}/decision`,{action,version:selected.version,idempotency_key:crypto.randomUUID(),evidence_reviewed:reviewed});
    choose(p);setPlans(await api('/planning/plans'));setNotice('状态已保存：'+statuses[p.status]);
  }
  const dirty=JSON.stringify(draft)!==JSON.stringify(selected?.draft??null);
  const editable=selected && ['awaiting_approval','needs_review','paused'].includes(selected.status) && !selected.stale;
  const structured=draft?.contract_version==='planning-v2.1';
  const constraints=profile.structured_constraints??emptyConstraints;
  function setConstraint<K extends keyof Constraints>(key:K,value:Constraints[K]){setProfile({...profile,structured_constraints:{...constraints,[key]:value}});}
  function updateChoice(index:number,values:Partial<Choice>){if(!draft?.selections)return;const next=structuredClone(draft);Object.assign(next.selections![index],values);setDraft(next);setReviewed(false);}
  const textFields: [keyof Profile,string][]=[['equipment','器材'],['setting','场地'],['activity_preferences','活动偏好'],['excluded_movements','不适合的动作'],['diet_preferences','饮食偏好'],['allergies','过敏信息（空白表示未知）'],['dietary_restrictions','饮食限制'],['baseline','可选身体与活动基线'],['constraints','其他主动确认的约束']];
  return <section className="plan-center" aria-label="计划中心">
    <div className="card"><h2>和 Lucky 一起，把习惯变成可调整的小计划</h2><p>一般成年人的生活习惯支持。先审阅，再批准；未填写不等于没有限制。</p></div>
    {error&&<p role="alert" className="error">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {busy&&<p role="status">正在处理并保存，请稍候。生成过程可能需要较长时间；关闭页面后可从历史计划查看状态。</p>}
    <details className="card" open={!profile.version}><summary>目标与个人约束 · {profile.version?'已保存':'请先填写'}</summary>
      <form onSubmit={e=>{e.preventDefault();void act(async()=>{setProfile(await request<Profile>('/profile',profile,'PUT'));setNotice('画像已保存；已有待审批草稿可能失效。');});}}>
        <details><summary>确认结构化限制（未知不等于没有）</summary>
          <label>过敏信息状态<select value={constraints.allergy_status} onChange={e=>setConstraint('allergy_status',e.target.value as 'unknown'|'known')}><option value="unknown">未知</option><option value="known">已核对所选过敏原</option></select></label>
          {([['allergen_ids','过敏原',{peanut:'花生',milk:'牛奶',egg:'鸡蛋',wheat:'小麦',seafood:'海鲜',tree_nut:'树坚果'}],['forbidden_action_ids','禁止动作',{jump:'跳跃',burpee:'波比跳',strength:'力量',walk:'步行',mobility:'轻缓活动'}],['dietary_ids','饮食限制',{vegetarian:'蛋奶素',vegan:'纯素'}],['equipment_ids','已确认设备',{mat:'瑜伽垫',dumbbell:'哑铃'}],['preference_ids','活动偏好',{easy_walk:'步行',mobility:'轻缓活动',strength_beginner:'基础力量'}]] as [keyof Pick<Constraints,'allergen_ids'|'forbidden_action_ids'|'dietary_ids'|'equipment_ids'|'preference_ids'>,string,Record<string,string>][]).map(([key,label,options])=><fieldset key={key}><legend>{label}</legend>{Object.entries(options).map(([id,name])=><label key={id}><input type="checkbox" checked={constraints[key].includes(id)} onChange={e=>setConstraint(key,e.target.checked?[...constraints[key],id]:constraints[key].filter(x=>x!==id))}/>{label}：{name}</label>)}</fieldset>)}
          <label><input type="checkbox" checked={constraints.equipment_known} onChange={e=>setConstraint('equipment_known',e.target.checked)}/>已核对设备（未选表示无已确认设备）</label>
          <label><input type="checkbox" checked={constraints.experience_confirmed??false} onChange={e=>setConstraint('experience_confirmed',e.target.checked)}/>我确认所选运动经验，不把示例默认值当事实</label>
          <label><input type="checkbox" checked={constraints.confirmed} onChange={e=>setConstraint('confirmed',e.target.checked)}/>我确认以上结构化限制</label>
          <label><input type="checkbox" checked={constraints.legacy_reviewed} onChange={e=>setConstraint('legacy_reviewed',e.target.checked)}/>我已核对旧文字限制，必要限制已在上方表达；其他限制仍需逐项审阅</label>
          <p>医学适宜性始终未知；这些确认不是医学审核。</p>
        </details>
        <div className="plan-form-grid">
          <label>训练经验<select value={profile.experience} onChange={e=>setProfile({...profile,experience:e.target.value})}><option value="beginner">初学</option><option value="regular">规律参与</option><option value="experienced">有经验</option></select></label>
          <label>训练类型（逗号分隔）<input value={profile.training_types.join(',')} onChange={e=>setProfile({...profile,training_types:e.target.value.split(',').filter(Boolean)})}/></label>
          {textFields.map(([key,label])=><label key={key}>{label}<input value={String(profile[key]??'')} maxLength={300} onChange={e=>setProfile({...profile,[key]:e.target.value || (['allergies','baseline'].includes(key)?null:'')})}/></label>)}
        </div>
        <p>每天可用分钟：下列数字只是可修改的示例，不是运动建议。</p>
        <div className="plan-time-grid">{profile.available_minutes.map((n,i)=><label key={i}>第{i+1}天<input aria-label={`第${i+1}天可用分钟`} type="number" min={0} max={180} value={n} onChange={e=>setProfile({...profile,available_minutes:profile.available_minutes.map((v,j)=>i===j?Number(e.target.value):v)})}/></label>)}</div>
        <label className="plan-check"><input type="checkbox" checked={profile.adult_confirmed} onChange={e=>setProfile({...profile,adult_confirmed:e.target.checked})}/>我确认自己为成年人</label>
        <label className="plan-check"><input type="checkbox" checked={profile.general_lifestyle_confirmed} onChange={e=>setProfile({...profile,general_lifestyle_confirmed:e.target.checked})}/>我需要一般生活习惯支持；需医学或特殊运动指导时先咨询专业人员</label>
        <button disabled={busy}>保存画像</button>
      </form>
    </details>
    <form className="card" onSubmit={e=>{e.preventDefault();void act(async()=>{
      const goal=await request<{id:string}>('/goals',{title,focus,weeks,start_date:date});
      try {const p=await request<Plan>('/plans',{goal_id:goal.id,idempotency_key:crypto.randomUUID()});choose(p);setNotice('草稿已保存，尚未批准。');}
      finally {setPlans(await api('/planning/plans'));}
    });}}>
      <h3>创建计划目标</h3><div className="plan-form-grid">
      <label>目标<input value={title} onChange={e=>setTitle(e.target.value)} required maxLength={100}/></label>
      <label>主要方向<select value={focus} onChange={e=>setFocus(e.target.value)}><option value="general">一般健康</option><option value="strength">力量习惯</option><option value="endurance">耐力习惯</option><option value="regular_activity">规律活动</option><option value="weight_habits">体重管理相关习惯</option></select></label>
      <label>计划周数<input type="number" min={1} max={12} value={weeks} onChange={e=>setWeeks(Number(e.target.value))}/></label>
      <label>起始日期<input type="date" value={date} onChange={e=>setDate(e.target.value)} required/></label></div>
      <p>第一周逐日安排，后续只列阶段目标，通过复盘滚动更新。</p>
      <button disabled={busy||!profile.version}>生成待审批草稿</button>
    </form>
    <section className="card"><h3>历史计划与恢复</h3><button disabled={busy} onClick={()=>void act(load)}>刷新计划状态</button>
      {!plans.length&&<p>还没有计划。</p>}
      <div className="plan-list">{plans.map(p=><button key={p.id} onClick={()=>choose(p)} aria-pressed={selected?.id===p.id}>{p.draft?.title||'计划'} · {statuses[p.status]} · v{p.version}{p.stale?' · 资料已变化':''}</button>)}</div>
    </section>
    {selected&&<section className="card" data-testid="selected-plan"><h3>{statuses[selected.status]} · 版本 {selected.version}</h3>
      {selected.synthetic&&<p className="demo-label">合成数据环境，与真实用户记录隔离。</p>}
      <p>生成来源：{['DeepSeekPlanner','SlotDeepSeekPlanner'].includes(selected.generation_provider??'')?'DeepSeek 真实模型':['DemoPlanner','SlotDemoPlanner'].includes(selected.generation_provider??'')?'离线模板（不代表模型质量）':'尚无成功生成记录或旧版本来源未知'}</p>
      {selected.stale&&selected.status!=='published'&&<p role="alert">资料或记忆已改变，旧草稿已隐藏。请创建新计划，不能批准旧版本。</p>}
      {selected.error_code&&<p role="alert">处理错误：{selected.error_code}。可恢复；资料已变时请重新生成。</p>}
      {selected.attempts?.some(a=>a.errors.length>0)&&<details><summary>生成校验记录</summary>{selected.attempts.map((a,i)=><div key={i}>尝试{i+1} · {a.status}<ul>{a.errors.map((e,j)=><li key={j}>{e.path} · {e.rule}</li>)}</ul></div>)}</details>}
      {draft&&<><p>{draft.applicability}</p><ul>{draft.uncertainties.map((x,i)=><li key={i}>{x}</li>)}</ul>
        {structured&&<><p>日期、分钟、休息日与展示说明由系统生成；科学依据仍待人工审阅。</p>
          {!!draft.review?.review_issues.length&&<div role="alert">请修正复核项后保存，不能直接批准：<ul>{draft.review.review_issues.map((r,i)=><li key={i}>{r.path} · {r.rule}</li>)}</ul></div>}
          {editable&&draft.selections?.map((c,i)=><fieldset key={c.slot_id}><legend>槽位 {c.slot_id}</legend>
            <label>活动选择 {i+1}<select aria-label={`活动选择 ${i+1}`} value={c.catalog_id} onChange={e=>{const item=catalog.items[e.target.value];updateChoice(i,{catalog_id:e.target.value,action_type:item.action_type,ingredient_id:item.action_type==='activity'?null:c.ingredient_id});}}>{!catalog.items[c.catalog_id]&&<option value={c.catalog_id}>未知：{c.catalog_id}</option>}{Object.entries(catalog.items).filter(([,v])=>(c.action_type==='activity')===(v.action_type==='activity')).map(([id,v])=><option key={id} value={id}>{v.title}</option>)}</select></label>
            {c.action_type!=='activity'&&<label>食品标识 {i+1}<select aria-label={`食品标识 ${i+1}`} value={c.ingredient_id??''} onChange={e=>updateChoice(i,{ingredient_id:e.target.value||null})}><option value="">未知</option>{Object.entries(catalog.ingredients).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>}
            <label>一般理由 {i+1}<select aria-label={`一般理由 ${i+1}`} value={c.reason_code} onChange={e=>updateChoice(i,{reason_code:e.target.value})}>{Object.entries(catalog.reasons).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
            <label>待复核文字 {i+1}<textarea aria-label={`待复核文字 ${i+1}`} value={c.rationale} onChange={e=>updateChoice(i,{rationale:e.target.value})}/></label><p>自由文本不执行；可清空未证实的描述，使用上方受控理由。</p>
            <label>引用来源 {i+1}<select aria-label={`引用来源 ${i+1}`} value={c.evidence_ids[0]} onChange={e=>updateChoice(i,{evidence_ids:[e.target.value]})}>{sources.map(s=><option key={s.id} value={s.id}>{s.title} · {s.section}</option>)}</select></label>
          </fieldset>)}
        </>}
        <div className="plan-days">{draft.days.map((day,di)=><article className="plan-day" key={selected.id+':'+day.day}><h4>第 {day.day} 天</h4><p>{calendarDay(selected.goal?.start_date,day.day)}</p>
          {day.items.map((item,ii)=><div className="plan-item" key={ii}>
            {editable&&!structured?<><label>安排名称<input aria-label={`第${day.day}天安排${ii+1}`} value={item.title} onChange={e=>updateItem(di,ii,'title',e.target.value)}/></label><label>分钟<input type="number" min={0} max={180} value={item.minutes} onChange={e=>updateItem(di,ii,'minutes',Number(e.target.value))}/></label><label>安排说明<textarea value={item.instruction} onChange={e=>updateItem(di,ii,'instruction',e.target.value)}/></label></>:<><strong>{item.title}</strong><p>{item.minutes} 分钟 · {item.instruction}</p></>}
            <small>科学依据支持一般原则；具体安排需审阅。</small>
            {item.principle&&<p>来源原则（不证明具体日程）：{item.principle}</p>}
            {item.evidence_ids.map(id=>{const e=sources.find(s=>s.id===id);return e?<a key={id} href={e.url} target="_blank" rel="noreferrer">{e.title} · {e.section}</a>:<p key={id}>来源不可用：{id}</p>;})}
          </div>)}
          {selected.status==='published'&&<ExecutionForm day={day.day} previous={selected.execution.find(x=>x.day===day.day)} disabled={busy} onSave={body=>act(async()=>{choose(await request<Plan>(`/plans/${selected.id}/execution`,body));setNotice('执行记录已保存，修订历史保留。');})}/>}
        </article>)}</div>
        <h4>多周概览</h4><ol>{draft.weekly_outline.map((x,i)=><li key={i}>{x}</li>)}</ol>
      </>}
      {editable&&<><label>修改意见<textarea value={feedback} onChange={e=>setFeedback(e.target.value)}/></label>
        <button disabled={busy} onClick={()=>void act(async()=>{choose(await request<Plan>(`/plans/${selected.id}/${structured?'slots':'draft'}`,structured?{version:selected.version,output:{selections:draft?.selections},feedback}:{version:selected.version,draft,feedback},'PUT'));setPlans(await api('/planning/plans'));setNotice('修改已保存为新草稿版本，需重新审阅。');})}>保存草稿修改</button>
        <label className="plan-check"><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>我已逐项审阅资料、时间安排、个人限制与不确定性</label>
        {dirty&&<p>请先保存草稿修改，再批准新版本。</p>}
        <button disabled={busy||!reviewed||dirty||selected.status==='paused'||selected.status==='needs_review'||!!draft?.review?.review_issues.length} onClick={()=>void act(()=>decision('approve'))}>批准并发布计划</button>
        <button disabled={busy} onClick={()=>void act(()=>decision('reject'))}>拒绝草稿</button>
      </>}
      {!['published','cancelled','rejected'].includes(selected.status)&&<div className="plan-actions">
        <button disabled={busy} onClick={()=>void act(()=>decision(['paused','failed','needs_information'].includes(selected.status)?'resume':'pause'))}>{['paused','failed','needs_information'].includes(selected.status)?'恢复计划':'暂停稍后处理'}</button>
        <button disabled={busy} onClick={()=>void act(()=>decision('cancel'))}>取消计划</button>
      </div>}
      <details><summary>版本历史</summary>{selected.versions.map(v=><p key={v.version}>v{v.version} · {v.draft?.title||'旧上下文已失效'}{v.version===selected.published_version?' · 已发布':''}</p>)}</details>
      {selected.status==='published'&&<><h4>每周复盘</h4><p>可提前复盘；未记录不当作未完成。下一周仍需批准。</p><label>执行反馈<textarea value={feedback} onChange={e=>setFeedback(e.target.value)}/></label>
        <button disabled={busy} onClick={()=>void act(async()=>{const r=await request<{next_plan:Plan}>(`/plans/${selected.id}/review`,{idempotency_key:crypto.randomUUID(),feedback});choose(r.next_plan);setPlans(await api('/planning/plans'));setNotice('复盘已保存，下一周草稿待审批；原计划未改变。');})}>生成复盘与下一周草稿</button>
        {selected.reviews.map((r,i)=><p key={i}>已完成 {r.counts.complete} 天 · 部分完成 {r.counts.partial} 天 · 跳过 {r.counts.skipped} 天 · 休息 {r.counts.rest} 天 · 未记录 {r.unrecorded} 天。计划 {r.planned_minutes??'未知'} 分钟，已记录 {r.observed_minutes??'未知'} 分钟（未知时间未计入）。原因：{r.reported_reasons?.join('；')||'未填写'}。{r.note}</p>)}</>}
    </section>}
    <section className="card"><h3>训练、饮食与反馈记录</h3><form onSubmit={e=>{e.preventDefault();void act(async()=>{
      const previous=logs.find(x=>x.date===date&&x.kind===logKind);
      await request('/logs',{date,kind:logKind,content:logText,version:previous?.version||0});setLogs(await api('/planning/logs'));setLogText('');setNotice('手工记录已保存。');
    });}}><label>记录日期<input type="date" value={date} onChange={e=>setDate(e.target.value)} required/></label><label>记录类型<select value={logKind} onChange={e=>setLogKind(e.target.value)}><option value="training">训练</option><option value="diet">饮食</option><option value="feedback">反馈</option></select></label><label>实际记录<textarea value={logText} onChange={e=>setLogText(e.target.value)} required maxLength={1000}/></label><button disabled={busy}>保存手工记录</button></form>
      <details><summary>记录与修订历史（最近200条）</summary>{logs.map((l,i)=><p key={i}>{l.date} · {l.kind} · v{l.version}：{l.content}</p>)}</details>
    </section>
    <section className="card"><h3>科学资料库</h3><p>导入论文仅为摘要/元数据，默认待审核；不会自动成为已确认规划依据。未接食品营养数据库，不显示猜测营养值。</p>
      <label>一般文献关键词（不要填写私人健康信息）<input value={query} onChange={e=>setQuery(e.target.value)} maxLength={300}/></label>
      <button disabled={busy} onClick={()=>void act(async()=>{const rows=await request<Evidence[]>('/literature/search',{query});setSources(await api('/planning/evidence'));setNotice(`Europe PMC 返回 ${rows.length} 条；均待审核。`);})}>查询 Europe PMC</button>
      <details><summary>查看 {sources.length} 条来源</summary>{sources.map(s=><article key={s.id}><a href={s.url} target="_blank" rel="noreferrer">{s.title}</a><p>{s.content_scope} · {s.review_status} {s.pmid?`PMID ${s.pmid}`:''} {s.doi?`DOI ${s.doi}`:''}</p><p>{s.text}</p></article>)}</details>
    </section>
  </section>;
}

function ExecutionForm({day,previous,disabled,onSave}:{day:number;previous?:Execution;disabled:boolean;onSave:(body:Execution)=>Promise<void>}){
  const [status,setStatus]=useState(previous?.status||'complete'),[minutes,setMinutes]=useState(previous?.actual_minutes==null?'':String(previous.actual_minutes)),[note,setNote]=useState(previous?.note||'');
  useEffect(()=>{setStatus(previous?.status||'complete');setMinutes(previous?.actual_minutes==null?'':String(previous.actual_minutes));setNote(previous?.note||'');},[previous?.version]);
  return <form onSubmit={e=>{e.preventDefault();void onSave({day,status,actual_minutes:minutes===''?null:Number(minutes),note,version:previous?.version||0});}}>
    {previous&&<p>已记录：{previous.status} · v{previous.version}</p>}
    <label>执行情况<select value={status} onChange={e=>setStatus(e.target.value)}><option value="complete">完成</option><option value="partial">部分完成</option><option value="rest">休息</option><option value="skipped">跳过</option></select></label>
    <label>实际分钟（可留空）<input type="number" min={0} max={1440} value={minutes} onChange={e=>setMinutes(e.target.value)}/></label>
    <label>感受或跳过原因<input value={note} onChange={e=>setNote(e.target.value)} maxLength={1000}/></label><button disabled={disabled}>保存第{day}天执行</button>
  </form>;
}

import {useEffect, useRef, useState} from 'react';
import {api} from './api';
import type {KnowledgeSource} from './api';
import PlanResearch from './PlanResearch';
import type {ResearchReceipt} from './PlanResearch';
import PlanEvidenceDetails from './PlanEvidenceDetails';
import type {TaskSupport} from './PlanEvidenceDetails';
import {PixelIcon, WoodTag} from './ValleyUI';

type Choice = {slot_id:string;catalog_id:string;action_type:string;ingredient_id:string|null;reason_code:string;rationale:string;evidence_ids:string[]};
type Item = {slot_id:string;kind:string;title:string;instruction:string;minutes:number;evidence_ids:string[];principle?:string};
type Day = {day:number;date:string;items:Item[];assigned_plan_version?:number};
type Summary = {status_counts:Record<string,number>;coverage:number|null;observed_minutes_sum:number|null;minutes_unknown_slots:number;data_gaps:string[];safety_review_flags:string[]};
type Review = {review_id:string;mode:string;feedback:string;summary:Summary;note:string;narrative?:{observations:string[];limitations:string[];proposed_adjustments:{description:string;reason:string;change:string}[]};narrative_status?:string};
type Draft = {research?:ResearchReceipt|null;goal_id:string;title:string;days:Day[];selections:Choice[];weekly_summary:{overview:string;planned_minutes:number};execution_summary:{data_gaps:string[]}|null;review:{review_issues:{rule:string}[]};recommendation_support?:TaskSupport[];personalization_summary?:{window_days:number;meal_entries:number;training_records:number;training_reason_counts:Record<string,number>;previous_plan_ids:string[];note:string}};
type Execution = {slot_id:string;revision:number;status:string;actual_minutes:number|null;difficulty:string|null;reason_code:string|null;feedback:string;assigned_plan_version:number;has_record:boolean;reason_detail?:string};
type Cycle = {research?:ResearchReceipt|null;id:string;start_date:string;end_date:string;timezone:string;phase:string;effective_phase:string;revision:number;version:number;published_version:number|null;status:string;error_code?:string|null;stale:boolean;latest_draft:Draft|null;approved_plan:Draft|null;effective_schedule:Day[];execution:Execution[];reviews:Review[];generation_id:string|null;snapshot_digest:string|null;final_review_id:string|null;previous_plan_id:string|null;next_cycle?:Cycle;next_plan_id?:string;operation?:{id:string;state:string;revision:number;calls_reserved:number;call_limit:number;error_code:string|null}|null};
type Constraints = {confirmed:boolean;legacy_reviewed:boolean;allergy_status:'unknown'|'known';allergen_ids:string[];forbidden_action_ids:string[];dietary_ids:string[];equipment_known:boolean;equipment_ids:string[];experience_confirmed:boolean;preference_ids:string[];medical_status:'unknown';excluded_activity_ids?:string[];preferred_activity_ids?:string[]};
type Profile = {version:number;adult_confirmed:boolean;general_lifestyle_confirmed:boolean;available_minutes:number[];structured_constraints:Constraints;[key:string]:unknown};
type Catalog = {items:Record<string,{title:string;action_type:string;topic:string;roles?:string[];evidence_ids_allowed?:string[];review_status?:string}>;ingredients:Record<string,string>};
type LegacyConfirmation = {plan_id:string;published_version:number;last_effective_date:string;timezone:string;confirmed_ended:boolean};
type LegacyBridge = {previous_plan_id:string;confirmed_review_id:string;confirmations:LegacyConfirmation[]};
type LegacyTransition = {plans:{plan_id:string;published_version:number}[];bridge:LegacyBridge|null;stale:boolean};
const constraints:Constraints = {confirmed:false,legacy_reviewed:false,allergy_status:'unknown',allergen_ids:[],forbidden_action_ids:[],dietary_ids:[],equipment_known:false,equipment_ids:[],experience_confirmed:false,preference_ids:[],medical_status:'unknown'};
const initial:Profile = {version:0,adult_confirmed:false,general_lifestyle_confirmed:false,available_minutes:[20,20,0,20,20,20,0],structured_constraints:constraints};
const phases:Record<string,string> = {planning:'待规划',scheduled:'已批准 · 尚未开始',active:'周期执行中',awaiting_review:'已到期 · 待复盘',closed:'周期已结束'};
const reviewLabels:Record<string,string>={research_scope_pending:'研究解释与个人适用性待审核',specific_action_evidence_insufficient:'专项行动依据不足，仅限一般习惯候选',online_evidence_unavailable_or_empty:'在线证据不可用或没有结果',research_interpretation_unverified:'研究解读尚未获人工核对',individual_suitability:'个人适宜性未确认或仍有不适',constraints_confirmation:'限制条件尚未确认',unmodeled_constraints:'有需要逐项核对的文字限制',activity_detail_unreviewed:'动作细节尚未审核',evidence_support_scope:'来源人群或具体建议的支持范围待核对',model_explanation_requires_review:'AI自由文字理由需要审阅',nutrition_diversity:'饮食习惯种类不足',goal_time_conflict:'当前时间只能安排轻缓任务，与力量目标不一致',goal_alignment:'任务与所选目标重点不一致',safety_review_required:'执行反馈存在需要复核的安全不确定性',evidence_scope_not_verified:'来源内容或任务支持范围未核对'};
const recordReasons:Record<string,string>={time_shortage:'时间不足',fatigue:'疲劳',pain_or_discomfort:'疼痛或不适',active_rest:'主动休息',unknown:'原因未记录'};
const statuses:Record<string,string> = {awaiting_approval:'待审批',needs_review:'待复核',needs_information:'资料待补充',published:'已批准',failed:'生成失败',paused:'已暂停',rejected:'已拒绝',cancelled:'已取消',running:'正在生成'};
function following(dt:string){const d=new Date(dt+'T00:00:00Z');d.setUTCDate(d.getUTCDate()+1);return d.toISOString().slice(0,10);}

export default function RollingPlanCenter({onHistory,productEnabled=false,initialPlanId}:{onHistory?:()=>void;productEnabled?:boolean;initialPlanId?:string}){
  const [profile,setProfile]=useState<Profile>(initial),[cycles,setCycles]=useState<Cycle[]>([]),[selected,setSelected]=useState<Cycle|null>(null);
  const [today,setToday]=useState(''),[zone,setZone]=useState('Asia/Shanghai'),[date,setDate]=useState('');
  const [focus,setFocus]=useState('general'),[explain,setExplain]=useState(true),[prepareNext,setPrepareNext]=useState(false);
  const [title,setTitle]=useState('建立可坚持的健康习惯'),[domain,setDomain]=useState('activity'),[horizon,setHorizon]=useState('');
  const [catalog,setCatalog]=useState<Catalog>({items:{},ingredients:{}}),[evidence,setEvidence]=useState<KnowledgeSource[]>([]);
  const [choices,setChoices]=useState<Choice[]>([]),[reviewed,setReviewed]=useState(false),[missing,setMissing]=useState(false),[early,setEarly]=useState(false);
  const [feedback,setFeedback]=useState(''),[report,setReport]=useState<Review|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const keys=useRef(new Map<string,string>()),goal=useRef<{signature:string;id:string}|null>(null);
  const [history,setHistory]=useState<{id:string;status:string;version:number}[]>([]);
  const [synthetic,setSynthetic]=useState(false);
  const [retryUnknown,setRetryUnknown]=useState(false);
  const [transition,setTransition]=useState<LegacyTransition>({plans:[],bridge:null,stale:false});
  const [legacyEnds,setLegacyEnds]=useState<Record<string,{date:string;zone:string;confirmed:boolean}>>({}),[legacyAnchor,setLegacyAnchor]=useState('');
  const key=(path:string,body:unknown)=>{const name=path+JSON.stringify(body);if(!keys.current.has(name))keys.current.set(name,crypto.randomUUID());return keys.current.get(name)!;};
  const send=<T,>(path:string,body:Record<string,unknown>,method='POST')=>api<T>('/planning/rolling'+path,{method,body:JSON.stringify({...body,idempotency_key:key(path,body)})});
  function choose(c:Cycle){setSelected(c);setChoices(structuredClone(c.latest_draft?.selections??[]));setReviewed(false);setMissing(false);setEarly(false);setReport(c.reviews.at(-1)??null);if(c.phase==='closed')setDate(c.end_date>=today?following(c.end_date):today);}
  async function refresh(id?:string){const list=await api<Cycle[]>('/planning/rolling/cycles');setCycles(list);const next=list.find(c=>c.id===(id??selected?.id));if(next)choose(next);}
  async function act(fn:()=>Promise<void>){setBusy(true);setError('');setNotice('');try{await fn();}catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}}
  useEffect(()=>{void Promise.all([api<Profile|null>('/planning/profile'),api<Cycle[]>('/planning/rolling/cycles'),api<{today:string;timezone:string;synthetic?:boolean}>('/healthcheck'),productEnabled?api<{items:Catalog['items']}>('/planning/product/catalog').then(c=>({...c,ingredients:{}})):api<Catalog>('/planning/catalog'),api<KnowledgeSource[]>('/planning/evidence'),api<typeof history>('/planning/plans'),api<LegacyTransition>('/planning/rolling/legacy-transition')]).then(([p,list,h,c,e,old,t])=>{if(p)setProfile({...p,structured_constraints:p.structured_constraints??constraints});setCycles(list);setToday(h.today);setZone(h.timezone);setDate(h.today);setSynthetic(!!h.synthetic);setCatalog(c);setEvidence(e);setHistory(old);setTransition(t);if(initialPlanId){const target=list.find(c=>c.id===initialPlanId);if(target)choose(target);}setLegacyAnchor(t.bridge?.previous_plan_id??'');setLegacyEnds(Object.fromEntries(t.plans.map(plan=>{const end=t.bridge?.confirmations.find(x=>x.plan_id===plan.plan_id);return [plan.plan_id,{date:end?.last_effective_date??'',zone:end?.timezone??h.timezone,confirmed:false}];})));}).catch(e=>setError(e.message));},[]);
  useEffect(()=>{if(initialPlanId)void refresh(initialPlanId);},[initialPlanId]);
  const draft=selected?.latest_draft;
  const dirty=JSON.stringify(choices)!==JSON.stringify(draft?.selections??[]);
  const pending=!!selected&&selected.phase!=='closed'&&!!draft&&selected.version!==selected.published_version;
  const needsMissing=!!draft?.execution_summary?.data_gaps.length;
  const update=(index:number,change:Partial<Choice>)=>{setChoices(old=>old.map((c,i)=>i===index?{...c,...change}:c));setReviewed(false);};
  const saved=async(c:Cycle,message:string)=>{await refresh(c.next_cycle?.id??c.id);setNotice(c.next_cycle?'下一周期候选已提出，尚未批准。':message);};
  async function create(){
    if(!date)return;
    const signature=JSON.stringify({title,domain,horizon,focus});
    if(!goal.current||goal.current.signature!==signature){const g=await api<{id:string}>('/planning/rolling/goals',{method:'POST',body:JSON.stringify({title,primary_domain:domain,...(productEnabled?{contract_version:'planning-v2.3',focus}:{}),target_horizon:horizon?{kind:'duration',weeks:Number(horizon),anchor_date:date}:null})});goal.current={signature,id:g.id};}
    const cycle=await send<Cycle>('/cycles',{goal_id:goal.current.id,start_date:date,timezone:zone,...(transition.bridge?{previous_plan_id:transition.bridge.previous_plan_id,confirmed_review_id:transition.bridge.confirmed_review_id}:{})});await saved(cycle,'七日草稿已保存，等待逐项审阅。');
  }
  async function decision(action:string){if(!selected)return;const c=await send<Cycle>(`/cycles/${selected.id}/decisions`,{action,version:selected.version,generation_id:selected.generation_id,snapshot_digest:selected.snapshot_digest,expected_cycle_revision:selected.revision,evidence_reviewed:reviewed,missing_data_acknowledged:missing});await saved(c,'决定已保存。');}
  async function review(mode:string,retry=false){if(!selected)return;const r=await send<Review>(`/cycles/${selected.id}/reviews`,{mode,feedback,...(productEnabled?{explain,retry_explanation:retry}: {})});await refresh(selected.id);setReport(r);setNotice(mode==='interim'?'截至当前记录的复盘已保存；周期继续。':'最终复盘已保存，尚未结束周期。');}
  return <section className="plan-center" aria-label="滚动计划中心">
    <div className="card"><h2>滚动七日计划</h2><p>每个周期只有一份七日安排与周概览，逐项审阅后发布。未记录保留为未知。</p></div>
    {synthetic&&<p className="demo-label">{productEnabled?'合成环境，使用虚构数据；请核对本次 Provider 与来源。':'合成环境，离线模板不代表真实模型规划质量。'}</p>}
    {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{busy&&<p role="status">正在保存，请稍候。</p>}
    <details className="card" open={!profile.version}><summary>画像与时间预算</summary>
      <form onSubmit={e=>{e.preventDefault();void act(async()=>{const p=await api<Profile>('/planning/profile',{method:'PUT',body:JSON.stringify(profile)});setProfile(p);await refresh();setNotice('画像已保存；旧候选可能失效。');});}}>
        <label><input type="checkbox" checked={profile.adult_confirmed} onChange={e=>setProfile({...profile,adult_confirmed:e.target.checked})}/>我确认自己为成年人</label>
        <label><input type="checkbox" checked={profile.general_lifestyle_confirmed} onChange={e=>setProfile({...profile,general_lifestyle_confirmed:e.target.checked})}/>我需要一般生活习惯支持</label>
        {productEnabled&&<>
          <label>年龄（可留空）<input type="number" min={18} max={120} value={String(profile.age_years??'')} onChange={e=>setProfile({...profile,age_years:e.target.value?Number(e.target.value):null})}/></label>
          <label>活动经验<select value={String(profile.experience??'beginner')} onChange={e=>setProfile({...profile,experience:e.target.value})}><option value="beginner">初学</option><option value="regular">规律活动</option><option value="experienced">有经验</option></select></label>
          <fieldset><legend>已确认器材与环境</legend>{Object.entries({mat:'垫子',dumbbell:'哑铃',resistance_band:'弹力带',bicycle:'自行车',chair:'稳固座椅',wall:'墙面'}).map(([id,label])=><label key={id}><input type="checkbox" checked={profile.structured_constraints.equipment_ids.includes(id)} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,equipment_ids:e.target.checked?[...profile.structured_constraints.equipment_ids,id]:profile.structured_constraints.equipment_ids.filter(x=>x!==id)}})}/>{label}</label>)}</fieldset>
          <label><input type="checkbox" checked={profile.structured_constraints.equipment_known} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,equipment_known:e.target.checked}})}/>已核对器材，未选择表示无器械</label>
          <label><input type="checkbox" checked={profile.structured_constraints.experience_confirmed} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,experience_confirmed:e.target.checked}})}/>已确认活动经验</label>
          <label><input type="checkbox" checked={Boolean(profile.suitability_confirmed)} onChange={e=>setProfile({...profile,suitability_confirmed:e.target.checked})}/>已核对一般活动适用范围，个体医学适宜性仍待审</label>
          <fieldset><legend>仍未解决的不适（将进入复核）</legend>{Object.entries({pain:'疼痛',knee_discomfort:'膝盖不适',fatigue:'疲劳',dizziness:'头晕',other:'其他'}).map(([id,label])=><label key={id}><input type="checkbox" checked={((profile.symptom_flags??[]) as string[]).includes(id)} onChange={e=>setProfile({...profile,symptom_flags:e.target.checked?[...((profile.symptom_flags??[]) as string[]),id]:((profile.symptom_flags??[]) as string[]).filter(x=>x!==id)})}/>{label}</label>)}</fieldset>
        </>}
        {profile.available_minutes.map((v,i)=><label key={i}>第{i+1}日可用分钟<input type="number" min={0} max={180} value={v} onChange={e=>setProfile({...profile,available_minutes:profile.available_minutes.map((n,j)=>i===j?Number(e.target.value):n)})}/></label>)}
        <label>过敏信息状态<select value={profile.structured_constraints.allergy_status} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,allergy_status:e.target.value as 'known'|'unknown'}})}><option value="unknown">未知</option><option value="known">已核对所选过敏原</option></select></label>
        <label><input type="checkbox" checked={profile.structured_constraints.allergen_ids.includes('peanut')} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,allergen_ids:e.target.checked?[...new Set([...profile.structured_constraints.allergen_ids,'peanut'])]:profile.structured_constraints.allergen_ids.filter(x=>x!=='peanut')}})}/>花生过敏原</label>
        <label><input type="checkbox" checked={profile.structured_constraints.confirmed} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,confirmed:e.target.checked}})}/>我确认结构化限制</label>
        {productEnabled&&<><fieldset><legend>明确排除的活动</legend>{Object.entries(catalog.items).filter(([,v])=>v.topic==='activity').map(([id,v])=><label key={id}><input type="checkbox" checked={(profile.structured_constraints.excluded_activity_ids??[]).includes(id)} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,excluded_activity_ids:e.target.checked?[...(profile.structured_constraints.excluded_activity_ids??[]),id]:(profile.structured_constraints.excluded_activity_ids??[]).filter(x=>x!==id)}})}/>不安排：{v.title}</label>)}</fieldset><fieldset><legend>已确认活动偏好</legend>{Object.entries(catalog.items).filter(([,v])=>v.topic==='activity').map(([id,v])=><label key={id}><input type="checkbox" checked={(profile.structured_constraints.preferred_activity_ids??[]).includes(id)} onChange={e=>setProfile({...profile,structured_constraints:{...profile.structured_constraints,preferred_activity_ids:e.target.checked?[...(profile.structured_constraints.preferred_activity_ids??[]),id]:(profile.structured_constraints.preferred_activity_ids??[]).filter(x=>x!==id)}})}/>偏好：{v.title}</label>)}</fieldset></>}
        <p>既有其他限制会完整保留；无法结构化的健康限制仍需人工复核。</p><button disabled={busy}>保存画像</button>
      </form>
    </details>
    {transition.plans.length>0&&<form className="card" aria-label="历史计划衔接" onSubmit={e=>{e.preventDefault();void act(async()=>{
      const bridge=await send<LegacyBridge>('/legacy-transition',{selected_plan_id:legacyAnchor,confirmations:transition.plans.map(p=>({...p,last_effective_date:legacyEnds[p.plan_id].date,timezone:legacyEnds[p.plan_id].zone,confirmed_ended:legacyEnds[p.plan_id].confirmed}))});
      setTransition({...transition,bridge,stale:false});setLegacyEnds(old=>Object.fromEntries(Object.entries(old).map(([id,v])=>[id,{...v,confirmed:false}])));setNotice('历史结束情况已确认；原计划与按天记录完整保留。');
    });}}>
      <h3>确认历史计划的结束情况</h3><p>逐份核实最后实际生效日期和时区，再选择最后使用的计划。历史按天记录不换算为槽位完成率。</p>
      {transition.stale&&<p role="alert">历史执行记录已改变，请重新核对衔接。</p>}
      {transition.plans.map(p=><fieldset key={p.plan_id}><legend>历史计划 {p.plan_id} · 已批准 v{p.published_version}</legend>
        <label>最后生效日期 {p.plan_id}<input type="date" aria-label={`最后生效日期 ${p.plan_id}`} required max={today} value={legacyEnds[p.plan_id]?.date??''} onChange={e=>setLegacyEnds({...legacyEnds,[p.plan_id]:{...legacyEnds[p.plan_id],date:e.target.value}})}/></label>
        <label>历史时区 {p.plan_id}<input aria-label={`历史时区 ${p.plan_id}`} required value={legacyEnds[p.plan_id]?.zone??zone} onChange={e=>setLegacyEnds({...legacyEnds,[p.plan_id]:{...legacyEnds[p.plan_id],zone:e.target.value}})}/></label>
        <label><input type="checkbox" checked={legacyEnds[p.plan_id]?.confirmed??false} onChange={e=>setLegacyEnds({...legacyEnds,[p.plan_id]:{...legacyEnds[p.plan_id],confirmed:e.target.checked}})}/>我确认历史计划 {p.plan_id} 已结束</label>
      </fieldset>)}
      <label>最后使用的历史计划<select aria-label="最后使用的历史计划" required value={legacyAnchor} onChange={e=>setLegacyAnchor(e.target.value)}><option value="">请选择已核实的前驱</option>{transition.plans.map(p=><option key={p.plan_id} value={p.plan_id}>{p.plan_id} · v{p.published_version}</option>)}</select></label>
      <button disabled={busy||!legacyAnchor||transition.plans.some(p=>!legacyEnds[p.plan_id]?.date||!legacyEnds[p.plan_id]?.confirmed)}>确认历史计划衔接</button>
      {transition.bridge&&!transition.stale&&<p>已有明确的历史衔接确认，首个滚动周期仍需单独审批。</p>}
    </form>}
    <form className="card" onSubmit={e=>{e.preventDefault();void act(create);}}>
      <h3>创建首个七日周期</h3><label>长期目标<input required value={title} onChange={e=>setTitle(e.target.value)}/></label>
      <label>主要目标领域<select value={domain} onChange={e=>{setDomain(e.target.value);setFocus(e.target.value==='activity'?'general':'balanced_foods');}}><option value="activity">活动习惯</option><option value="nutrition">营养习惯</option></select></label>
      {productEnabled&&<label>本次重点<select value={focus} onChange={e=>setFocus(e.target.value)}>{Object.entries(domain==='activity'?{general:'一般活动',strength:'基础力量',endurance:'低冲击有氧',strength_endurance:'力量与耐力结合',mobility:'活动度与恢复'}:{balanced_foods:'饮食均衡',varied_protein:'蛋白质来源多样性',meal_routine:'餐次与记录习惯'}).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>}
      <label>长期目标期限（周，可留空）<input type="number" min={1} max={520} value={horizon} onChange={e=>setHorizon(e.target.value)}/></label>
      <label>周期开始日期<input type="date" required min={today} value={date} onChange={e=>setDate(e.target.value)}/></label><p>详细计划固定七日 · {zone}</p>
      <button disabled={busy||cycles.some(c=>c.phase!=='closed')||transition.plans.length>0&&(!transition.bridge||transition.stale)}>生成七日草稿</button>
    </form>
    <section className="card"><h3>周期历史</h3>{cycles.map(c=><button key={c.id} onClick={()=>choose(c)}>{c.start_date} 至 {c.end_date} · {phases[c.effective_phase]} · v{c.version}</button>)}{history.length>0&&<p>另有 {history.length} 份历史 V2/V2.1 计划，原契约与记录已保留；切换前需明确确认其结束情况。</p>}{onHistory&&<button onClick={onHistory}>查看历史计划与执行记录</button>}</section>
    {selected&&<section className="card cycle-board" data-testid="rolling-cycle" data-plan-state={selected.status}><h3>{phases[selected.effective_phase]} · {statuses[selected.status]} · 版本 {selected.version}</h3>
      <p>{selected.start_date} 至 {selected.end_date} · {selected.timezone}</p>
      {selected.error_code==='PLAN_EVIDENCE_REQUIRED'&&<p role="alert">现有已核对资料不足以支持这个具体目标。请先检索并核对来源；未调用计划模型，论文不会自动变为已审证据。</p>}
      {selected.stale&&<p role="alert">输入已改变，旧候选已隐藏，请重新取数并审阅。</p>}
      {draft&&<><h4>本周期周概览</h4><p>{draft.weekly_summary.overview} 总安排 {draft.weekly_summary.planned_minutes} 分钟。</p>
        {draft.personalization_summary&&<details><summary>为什么这样安排：本次使用的实际资料</summary><p>近{draft.personalization_summary.window_days}日有 {draft.personalization_summary.training_records} 条训练日志、{draft.personalization_summary.meal_entries} 条餐食记录，参考了 {draft.personalization_summary.previous_plan_ids.length} 个已批准历史周期。</p>{Object.entries(draft.personalization_summary.training_reason_counts).map(([k,n])=><p key={k}>实际训练反馈 {recordReasons[k]??k}：{n} 条</p>)}<p>{draft.personalization_summary.note}</p></details>}
        {!!draft.review.review_issues.length&&<p role="alert">待复核：{draft.review.review_issues.map(x=>productEnabled?(reviewLabels[x.rule]??x.rule):x.rule).join('、')}</p>}
      </>}
      <PlanResearch research={draft?.research??selected.research}/>
      <div className="plan-days valley-days">
        {(selected.effective_schedule.length ? selected.effective_schedule : draft?.days ?? []).map(day => (
          <article className="plan-day" key={day.date}>
            <h4><PixelIcon name="board" size={18} /> <time dateTime={day.date}>{day.date}</time> · 第 {day.day} 日</h4>
            {day.items.map(item => {
              const record = selected.execution.find(entry => entry.slot_id === item.slot_id);
              const kind = item.kind === 'rest' ? 'rest' : item.kind === 'diet' ? 'food'
                : item.slot_id.split(':')[1]?.startsWith('strength') ? 'strength' : 'activity';
              const labels = { rest: '休息', food: '饮食', strength: '力量', activity: '活动' };
              return <div key={item.slot_id} className="plan-item">
                <div className="plan-item-title"><PixelIcon name={kind} />
                  <strong>{item.title}</strong><WoodTag>{labels[kind]}</WoodTag>
                  {record?.has_record && record.status === 'completed' && <WoodTag tone="active"><PixelIcon name="check" size={14} />完成</WoodTag>}
                </div>
                <p>{item.minutes} 分钟 · {item.instruction}</p>
                {item.principle && <p>一般来源原则：{item.principle}</p>}
                <PlanEvidenceDetails support={draft?.recommendation_support?.find(entry => entry.slot_id === item.slot_id)} />
                {item.evidence_ids.map(id => {
                  const source = evidence.find(entry => entry.id === id);
                  return source ? <a key={id} href={source.url} target="_blank" rel="noreferrer">{source.title}</a> : null;
                })}
                {day.assigned_plan_version && item.kind !== 'rest' && day.date <= today &&
                  <SlotRecord key={item.slot_id} record={record} item={item} version={day.assigned_plan_version}
                    disabled={busy} save={body => act(async () => {
                      await saved(await send<Cycle>(`/cycles/${selected.id}/executions`, body), '执行记录已保存，修订历史保留。');
                    })} />}
              </div>;
            })}
          </article>
        ))}
      </div>
      {draft&&<>
        {(pending||selected.published_version!==null)&&selected.phase!=='closed'&&choices.map((c,i)=><fieldset key={c.slot_id} disabled={busy||selected.published_version!==null&&c.slot_id.slice(0,10)<=today}>
          <legend>{c.slot_id.slice(0,10)} 候选选择</legend><label>槽位选择 {i+1}<select aria-label={`槽位选择 ${i+1}`} value={c.catalog_id} onChange={e=>{const item=catalog.items[e.target.value];update(i,{catalog_id:e.target.value,action_type:item.action_type,ingredient_id:productEnabled||item.action_type==='activity'?null:c.ingredient_id,...(productEnabled?{evidence_ids:item.evidence_ids_allowed??c.evidence_ids}:{})});}}>{Object.entries(catalog.items).filter(([,v])=>productEnabled?!!v.roles?.includes(c.slot_id.split(':')[1]?.replace(/[12]$/,'')):(v.action_type==='activity')===(c.action_type==='activity')).map(([id,v])=><option key={id} value={id}>{v.title}</option>)}</select></label>
          {!productEnabled&&c.action_type!=='activity'&&<label>食品标识 {i+1}<select aria-label={`食品标识 ${i+1}`} value={c.ingredient_id??''} onChange={e=>update(i,{ingredient_id:e.target.value||null})}><option value="">未知</option>{Object.entries(catalog.ingredients).map(([id,v])=><option key={id} value={id}>{v}</option>)}</select></label>}
          <label>待复核理由 {i+1}<textarea aria-label={`待复核理由 ${i+1}`} value={c.rationale} onChange={e=>update(i,{rationale:e.target.value})}/></label>
          <label>证据来源 {i+1}<select aria-label={`证据来源 ${i+1}`} value={c.evidence_ids[0]??''} onChange={e=>update(i,{evidence_ids:[e.target.value]})}>{evidence.filter(s=>!productEnabled||catalog.items[c.catalog_id]?.evidence_ids_allowed?.includes(s.id)).map(s=><option key={s.id} value={s.id}>{s.title}</option>)}</select></label>
        </fieldset>)}
        {selected.phase!=='closed'&&<button disabled={busy||!dirty} onClick={()=>void act(async()=>{await saved(await send<Cycle>(`/cycles/${selected.id}/slots`,{version:selected.version,expected_cycle_revision:selected.revision,output:{selections:choices}},'PUT'),'新候选已保存，需重新审阅。');})}>保存候选修改</button>}
        {pending&&<><label><input type="checkbox" checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>我已逐项审阅当前版本与来源</label>{needsMissing&&<label><input type="checkbox" checked={missing} onChange={e=>setMissing(e.target.checked)}/>我确认上一周期数据不完整</label>}
          <button disabled={busy||dirty||!reviewed||selected.status!=='awaiting_approval'||needsMissing&&!missing} onClick={()=>void act(()=>decision('approve'))}>批准当前七日版本</button>
          <button disabled={busy} onClick={()=>void act(()=>decision('reject'))}>拒绝当前候选</button></>}
      </>}
      {(selected.status==='needs_information'||selected.stale||selected.status==='failed')&&selected.phase!=='closed'&&<button disabled={busy} onClick={()=>void act(async()=>{const c=await send<Cycle>(`/cycles/${selected.id}/generations`,{base_version:selected.version,expected_cycle_revision:selected.revision,...(selected.published_version===null?{start_date:date}:{})});await saved(c,['failed','running'].includes(c.status)?'原操作尚未成功，额度不会重置；可检查错误或显式恢复。':'已生成基于最新资料的候选。');})}>重新取数生成候选</button>}
      {selected.operation&&['failed','unknown','running','reserved'].includes(selected.operation.state)&&selected.phase!=='closed'&&<div>
        <p>本次生成已预留 {selected.operation.calls_reserved}/{selected.operation.call_limit} 次尝试；恢复沿用原额度。</p>
        {selected.operation.state==='unknown'&&<label><input type="checkbox" checked={retryUnknown} onChange={e=>setRetryUnknown(e.target.checked)}/>我确认未知请求结果后显式重试</label>}
        <button disabled={busy||selected.operation.calls_reserved>=selected.operation.call_limit&&selected.version===0||selected.operation.state==='unknown'&&!retryUnknown} onClick={()=>void act(async()=>{const op=selected.operation!;await saved(await send<Cycle>(`/operations/${op.id}/resume`,{expected_operation_revision:op.revision,retry_unknown:retryUnknown}),'恢复结果已保存，仍受审批意图和输入快照约束。');})}>恢复未完成操作</button>
      </div>}
      {selected.published_version!==null&&<><h4>周期复盘</h4>{productEnabled&&<label><input type="checkbox" checked={explain} onChange={e=>setExplain(e.target.checked)}/>请 AI 解释实际记录并提出待审调整</label>}<label>周期反馈<textarea value={feedback} onChange={e=>setFeedback(e.target.value)}/></label><button disabled={busy} onClick={()=>void act(()=>review('interim'))}>复盘当前数据</button><button disabled={busy} onClick={()=>void act(()=>review('final'))}>生成最终复盘</button></>}
      {report&&<div><p>已报告完成 {report.summary.status_counts.completed} · 部分 {report.summary.status_counts.partial} · 跳过 {report.summary.status_counts.skipped} · 未记录 {report.summary.status_counts.not_recorded}</p><p>已知分钟小计：{report.summary.observed_minutes_sum??'未知'}；时长未知槽位 {report.summary.minutes_unknown_slots}。{report.note}</p>
        {report.narrative&&<><h4>AI 复盘解释 · 待人工核对</h4>{report.narrative.observations.map(x=><p key={x}>{x}</p>)}{report.narrative.proposed_adjustments.map((x,i)=><p key={i}>候选调整：{x.description}</p>)}{report.narrative.limitations.map(x=><p key={x}>局限：{x}</p>)}</>}{report.narrative_status==='failed'&&<p role="alert">AI 解释未完成，实际统计已保存，请核查原因。<button disabled={busy} onClick={()=>void act(()=>review(report.mode,true))}>显式重试复盘解释（最多一次）</button></p>}{report.mode==='final'&&<><label><input type="checkbox" checked={missing} onChange={e=>setMissing(e.target.checked)}/>我已核对复盘的数据缺口</label>{selected.effective_phase==='active'&&<label><input type="checkbox" checked={early} onChange={e=>setEarly(e.target.checked)}/>我明确提前结束本周期，原结束日期保留</label>}
          {productEnabled&&<label><input type="checkbox" checked={prepareNext} onChange={e=>setPrepareNext(e.target.checked)}/>结束后提出下一周期候选（仍需另行审批）</label>}
          <button disabled={busy||!!report.summary.data_gaps.length&&!missing||selected.effective_phase==='active'&&!early} onClick={()=>void act(async()=>{await saved(await send<Cycle>(`/cycles/${selected.id}/close`,{final_review_id:report.review_id,expected_cycle_revision:selected.revision,close_reason:selected.effective_phase==='active'?'early_end':'window_ended',missing_data_acknowledged:missing,...(productEnabled?{prepare_next:prepareNext}:{})}),'本周期已结束；下一周期尚未生成。');})}>确认结束本周期</button></>}
      </div>}
      {selected.phase==='closed'&&<><label>下一周期开始日期<input type="date" min={selected.end_date>=today?following(selected.end_date):today} value={date} onChange={e=>setDate(e.target.value)}/></label><button disabled={busy} onClick={()=>void act(async()=>{await saved(await send<Cycle>('/cycles',{goal_id:selected.approved_plan!.goal_id,previous_plan_id:selected.id,confirmed_review_id:selected.final_review_id,start_date:date,timezone:selected.timezone}),'下一周期草稿已生成，仍需审批。');})}>生成下一周期草稿</button></>}
    </section>}
  </section>;
}

function SlotRecord({record,item,version,disabled,save}:{record?:Execution;item:Item;version:number;disabled:boolean;save:(body:Record<string,unknown>)=>Promise<void>}){
  const [activeRest,setActiveRest]=useState(record?.reason_detail==='active_rest');
  const [status,setStatus]=useState(record?.has_record?record.status:''),[minutes,setMinutes]=useState(record?.actual_minutes==null?'':String(record.actual_minutes)),[difficulty,setDifficulty]=useState(record?.difficulty??''),[reason,setReason]=useState(record?.reason_code??''),[feedback,setFeedback]=useState(record?.feedback??'');
  useEffect(()=>{setStatus(record?.has_record?record.status:'');setMinutes(record?.actual_minutes==null?'':String(record.actual_minutes));setDifficulty(record?.difficulty??'');setReason(record?.reason_code??'');setFeedback(record?.feedback??'');},[record?.revision]);
  return <form onSubmit={e=>{e.preventDefault();void save({slot_id:item.slot_id,assigned_plan_version:version,expected_revision:record?.revision??0,status,actual_minutes:status==='not_recorded'||minutes===''?null:Number(minutes),difficulty:['skipped','not_recorded'].includes(status)?null:difficulty||null,reason_code:status==='not_recorded'?null:activeRest&&status==='skipped'?'other':reason||null,...(activeRest&&status==='skipped'?{reason_detail:'active_rest'}:{}),feedback});}}>
    <p>记录状态：{record?.has_record?record.status:'未记录'} · 修订 {record?.revision??0}</p>
    <label>执行情况 {item.slot_id}<select aria-label={`执行情况 ${item.slot_id}`} required value={status} onChange={e=>setStatus(e.target.value)}><option value="">请选择本次实际情况</option><option value="completed">完成</option><option value="partial">部分完成</option><option value="skipped">跳过</option><option value="not_recorded">撤回为未记录</option></select></label>
    <label>实际分钟 {item.slot_id}<input aria-label={`实际分钟 ${item.slot_id}`} type="number" min={0} max={1440} value={minutes} onChange={e=>setMinutes(e.target.value)}/></label>
    <label>难度 {item.slot_id}<select aria-label={`难度 ${item.slot_id}`} value={difficulty} onChange={e=>setDifficulty(e.target.value)}><option value="">未报告</option><option value="easy">过于简单</option><option value="appropriate">合适</option><option value="hard">困难</option></select></label>
    <label>原因 {item.slot_id}<select aria-label={`原因 ${item.slot_id}`} value={reason} onChange={e=>setReason(e.target.value)}><option value="">未填写</option><option value="unknown">不确定</option><option value="time_shortage">时间不足</option><option value="fatigue">疲劳</option><option value="pain_or_discomfort">疼痛或不适</option><option value="other">其他</option></select></label>
    {status==='skipped'&&<label><input type="checkbox" checked={activeRest} onChange={e=>setActiveRest(e.target.checked)}/>本次为主动休息</label>}
    <label>感受 {item.slot_id}<textarea aria-label={`感受 ${item.slot_id}`} value={feedback} onChange={e=>setFeedback(e.target.value)}/></label><button disabled={disabled||!status}>保存槽位执行 {item.slot_id}</button>
  </form>;
}

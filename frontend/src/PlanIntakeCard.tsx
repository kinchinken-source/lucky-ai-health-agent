import {useEffect,useRef,useState} from 'react';
import {api} from './api';

type Intake={id:string;revision:number;status:string;plan_id:string|null;questions:string[];missing_fields_count?:number;
 goal?:{title:string;primary_domain:string;focus:string;target_horizon?:{kind:string;weeks?:number;target_date?:string}};profile?:{available_minutes?:number[];experience?:string;age_years?:number;
 structured_constraints?:{equipment_ids?:string[];excluded_activity_ids?:string[];preferred_activity_ids?:string[];allergy_status?:string;allergen_ids?:string[];dietary_ids?:string[]};symptom_flags?:string[];diet_preferences?:string;activity_preferences?:string;training_days?:number[]};normalizations?:string[];
 unresolved_symptoms?:string[];memory_goal_conflicts?:{content:string}[];start_date?:string};

export default function PlanIntakeCard({intakeId,onOpen}:{intakeId:string;onOpen:(id:string)=>void}){
 const [intake,setIntake]=useState<Intake|null>(null),[adult,setAdult]=useState(false),[scope,setScope]=useState(false),
 [suitable,setSuitable]=useState(false),[remember,setRemember]=useState(false),[replace,setReplace]=useState(false),
 [busy,setBusy]=useState(false),[error,setError]=useState('');
 const keys=useRef(new Map<string,string>());
 async function load(){try{setIntake(await api<Intake>('/planning/product/intakes/'+intakeId));}catch(e){setError(e instanceof Error?e.message:'读取失败');}}
 useEffect(()=>{void load();},[intakeId]);
 async function confirm(){
  if(!intake)return;
  const body={revision:intake.revision,adult_confirmed:adult,general_scope_confirmed:scope,suitability_confirmed:suitable,remember_goal:remember,replace_goal_memory:replace};
  const sig=JSON.stringify(body);if(!keys.current.has(sig))keys.current.set(sig,crypto.randomUUID());
  setBusy(true);setError('');
  try{const result=await api<{plan_id:string}>('/planning/product/intakes/'+intakeId+'/confirm',{method:'POST',body:JSON.stringify({...body,idempotency_key:keys.current.get(sig)})});await load();onOpen(result.plan_id);}
  catch(e){setError(e instanceof Error?e.message:'生成失败，请检查提案状态后重试');}
  finally{setBusy(false);}
 }
 if(!intake)return <p role="status">正在核对需求…{error}</p>;
 return <section className="product-intake" aria-label="健康计划需求确认">
  <h3>{intake.plan_id?'计划草稿已关联':'请核对这份规划需求'}</h3>
  {error&&<p role="alert">{error}</p>}
  {intake.status==='stale'?<p role="alert">资料已更新，旧提案已隐藏。请继续对话，重新核对需求。</p>:<>
   {intake.goal&&<p><strong>{intake.goal.title}</strong> · {intake.goal.primary_domain==='activity'?'活动习惯':'饮食习惯'}</p>}
   {intake.goal?.target_horizon&&<p>长期目标期限：{intake.goal.target_horizon.weeks?intake.goal.target_horizon.weeks+'周':intake.goal.target_horizon.target_date}；本次详细计划仍为七日。</p>}
   {intake.profile?.available_minutes&&<p>从 {intake.start_date} 起七日可用分钟：{intake.profile.available_minutes.join(' / ')}。0 表示不安排额外任务。</p>}
   {intake.profile?.training_days&&<p>拟安排活动：第 {intake.profile.training_days.map(n=>n+1).join('、')} 日。</p>}
   {intake.normalizations?.map(n=><p key={n}>{n}</p>)}
   {intake.profile?.experience&&<p>经验：{{beginner:'初学',regular:'规律活动',experienced:'有经验'}[intake.profile.experience]??intake.profile.experience}</p>}
   {intake.profile?.structured_constraints?.equipment_ids&&<p>已提及器械：{intake.profile.structured_constraints.equipment_ids.join('、')||'无器械'}</p>}
   {!!intake.profile?.structured_constraints?.excluded_activity_ids?.length&&<p>明确排除的活动：{intake.profile.structured_constraints.excluded_activity_ids.join('、')}，生成时不会因历史偏好覆盖这些排除。</p>}
   <p>过敏信息：{intake.profile?.structured_constraints?.allergy_status==='known'?'已明确提供':'未知'}；已提及过敏原：{intake.profile?.structured_constraints?.allergen_ids?.join('、')||'未列出，仍须核对'}。</p>
   {!!intake.profile?.structured_constraints?.dietary_ids?.length&&<p>饮食限制：{intake.profile.structured_constraints.dietary_ids.join('、')}</p>}
   {(intake.profile?.diet_preferences||intake.profile?.activity_preferences)&&<p>已提及偏好：{intake.profile.diet_preferences} {intake.profile.activity_preferences}</p>}
   {!!intake.unresolved_symptoms?.length&&<p role="alert">有未解决的不适或症状，需要适宜性复核；一般确认不会清除它，也不会自动批准计划。</p>}
   {intake.questions?.map(q=><p key={q}>待补充：{q}</p>)}
   {intake.plan_id?<button onClick={()=>onOpen(intake.plan_id!)}>打开对应计划草稿</button>:<>
    {!!intake.memory_goal_conflicts?.length&&<p>当前长期目标记忆：{intake.memory_goal_conflicts.map(m=>m.content).join('；')}。本次目标不同，可选择保留原记忆。</p>}
    <label><input type="checkbox" checked={adult} onChange={e=>setAdult(e.target.checked)}/>我确认自己是成年人</label>
    <label><input type="checkbox" checked={scope} onChange={e=>setScope(e.target.checked)}/>我确认这些信息，用于一般生活习惯支持</label>
    <label><input type="checkbox" checked={suitable} onChange={e=>setSuitable(e.target.checked)}/>我已核对一般活动适用范围；未知适宜性仍需复核</label>
    <label><input type="checkbox" checked={remember} onChange={e=>setRemember(e.target.checked)}/>同时记住本次长期目标</label>
    {remember&&!!intake.memory_goal_conflicts?.length&&<label><input type="checkbox" checked={replace} onChange={e=>setReplace(e.target.checked)}/>明确替换已有长期目标记忆</label>}
    <button disabled={busy||!adult||!scope||!!intake.missing_fields_count||remember&&!!intake.memory_goal_conflicts?.length&&!replace} onClick={()=>void confirm()}>{busy?'正在生成待审草稿…':'确认信息并生成草稿'}</button>
    <p>这一步确认需求；计划生成后仍需单独审阅和批准。</p>
   </>}
  </>}
 </section>;
}

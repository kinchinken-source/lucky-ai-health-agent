import {useEffect,useState} from 'react';
import {api} from './api';
import MemoryPanel from './MemoryPanel';
type Window={days?:{date:string;steps:number|null;active_kcal:number|null;sleep_hours:number|null;is_demo:boolean}[];metrics:Record<string,{observed_days:number;missing_days:number;mean:number|null}>};
type Analysis={health_7d:Window;health_30d:Window;training_records:{date:string;minutes:number|null;content:string;difficulty:string|null;reason_code:string|null}[];training_reason_counts:Record<string,number>;confirmed_memories:{id:string;content:string;slot:string}[];nutrition_30d:{recorded_entries:number;unrecorded_days:number};previous_periods:{plan_id:string;start_date:string;end_date:string;execution_summary:{coverage:number|null;observed_minutes_sum:number|null;status_counts:Record<string,number>}|null}[]};
const metrics:Record<string,string>={steps:'步数',active_kcal:'活动 kcal',sleep_hours:'睡眠小时'};
const reasons:Record<string,string>={time_shortage:'时间不足',fatigue:'疲劳',pain_or_discomfort:'疼痛或不适',active_rest:'主动休息',other:'其他',unknown:'原因未记录'};
export default function HealthInsights(){
 const [data,setData]=useState<Analysis|null>(null),[error,setError]=useState(''),[memories,setMemories]=useState(false);
 function load(){setError('');void api<Analysis>('/planning/product/analysis').then(setData).catch(e=>setError(e.message));}
 useEffect(load,[]);
 return <section aria-label="最近健康记录与长期偏好"><h3>最近7–30日：记录与缺失</h3><button onClick={load}>刷新近期记录</button>
  {error&&<p role="alert">{error}</p>}{!data&&!error&&<p role="status">正在读取近期记录…</p>}
  {data&&<><p>以下是已记录数据的均值和覆盖度。unknown 不等于0，变化不构成健康诊断或增加训练量的依据。</p>
   {Object.entries(metrics).map(([id,label])=><article key={id}><h4>{label}</h4>{(['health_7d','health_30d'] as const).map(k=>{const m=data[k].metrics[id];return <p key={k}>{k==='health_7d'?'7日':'30日'}：均值 {m.mean===null?'unknown':Number(m.mean.toFixed(2))} · 已记录 {m.observed_days} 天 · 缺失 {m.missing_days} 天</p>;})}</article>)}
   <details><summary>查看每日记录与空缺</summary>{data.health_30d.days?.map(d=><p key={d.date}>{d.date} · 步数 {d.steps??'unknown'} · 活动 kcal {d.active_kcal??'unknown'} · 睡眠 {d.sleep_hours??'unknown'}{d.is_demo?' · 演示记录':''}</p>)}</details>
   <h4>实际训练反馈</h4>{Object.entries(data.training_reason_counts).map(([k,n])=><p key={k}>{reasons[k]??k}：{n} 条</p>)}
   {!data.training_records.length&&<p>近30日没有训练日志，不能推断没有训练。</p>}
   <p>近30日餐食记录 {data.nutrition_30d.recorded_entries} 条；未记录餐食的日期 {data.nutrition_30d.unrecorded_days} 天。</p>
   <h4>每周执行对比</h4>{data.previous_periods.map(p=><article key={p.plan_id}><strong>{p.start_date} 至 {p.end_date}</strong>{p.execution_summary?<p>已知分钟 {p.execution_summary.observed_minutes_sum??'unknown'} · 记录覆盖 {p.execution_summary.coverage===null?'unknown':Math.round(p.execution_summary.coverage*100)+'%'} · 未记录 {p.execution_summary.status_counts.not_recorded}</p>:<p>周期尚无最终确认复盘。</p>}</article>)}
   <h4>已确认长期偏好</h4>{data.confirmed_memories.map(m=><p key={m.id}>{m.content}</p>)}<button onClick={()=>setMemories(v=>!v)}>管理长期偏好</button>{memories&&<MemoryPanel/>}
  </>}
 </section>;
}

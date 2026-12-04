export type TaskSupport={slot_id:string;suggestion:string;source_ids:string[];within_curated_task_scope:boolean;beyond_evidence:boolean|null;human_review_status:string;basis_record_ids?:string[];sources:{id:string;title?:string;url?:string;population?:{label?:string;min_age?:number;max_age?:number|null};source_updated_on?:string;checked_on?:string;supporting_scope:string;content_scope:string;scope_issues:string[]}[]};
export default function PlanEvidenceDetails({support}:{support?:TaskSupport}){
 if(!support)return null;
 return <details className="plan-source-detail"><summary>核对本项建议的证据</summary>
  <p>建议：{support.suggestion}</p><p>一般任务范围核对：{support.within_curated_task_scope?'匹配已整理的来源范围':'尚未通过，需复核'}。个人剂量与医学适宜性：待人工审核。</p>
  <p>是否超出证据：{support.beyond_evidence===true?'发现支持范围问题':'个体适用性尚不能确定'}。来源存在不等于具体安排已经得到证明。</p>
  {!!support.basis_record_ids?.length&&<p>关联了 {support.basis_record_ids.length} 条实际记录或已确认偏好；这些关联仍需核对解释是否恰当。</p>}
  {support.sources.map(s=><article key={s.id}><p>{s.url?<a href={s.url} target="_blank" rel="noreferrer">{s.title??s.id}</a>:s.id} · {s.id}</p>
   <p>来源人群：{s.population?.label??(s.population?.min_age?`${s.population.min_age}岁及以上一般人群`:'未知，需核对')}</p>
   <p>支持范围：{s.supporting_scope}</p><p>来源更新：{s.source_updated_on??'unknown'} · 范围核对：{s.checked_on??'unknown'} · 文本范围：{s.content_scope}</p>
   {!!s.scope_issues.length&&<p role="alert">来源内容或人群范围尚需复核。</p>}
  </article>)}
 </details>;
}

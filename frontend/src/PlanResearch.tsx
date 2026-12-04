export type ResearchReceipt = {
  routing: {reason:string;missing_topics:string[]};
  scope_limit:string;human_health_review:string;review_reasons:string[];
  online_attempts:{source:string;status:string;external_results?:number;error_code?:string}[];
  references:{id:string;title:string;url?:string;summary:string;content_scope?:string;review_status?:string;population?:{label?:string};study_types?:string[];assessment:{disposition:string;reasons:string[]}}[];
  planner_notes?:{source_ids:string[];observation:string;limitations:string;personal_application:string}[];
};
const reasons:Record<string,string>={specific_action_evidence_insufficient:'专项行动依据不足：候选仅限一般习惯，尚不能确认达到专项目标。',research_scope_pending:'研究解释与个人适用性等待审核。',online_evidence_unavailable_or_empty:'在线来源不可用或没有结果，未补造证据。',population_mismatch:'来源人群与用户不匹配',population_unknown:'研究人群尚未核对',research_reference_pending:'研究参考待核对',source_retracted:'已标记撤稿',protocol_not_completed_results:'研究方案，尚非完成的结果'};
export default function PlanResearch({research}:{research?:ResearchReceipt|null}){
  if(!research)return null;
  return <section aria-label="计划研究依据" className="plan-day"><h4>计划研究依据 · 待人工审核</h4>
    <p>{research.scope_limit}</p><ul>{research.review_reasons.map(r=><li key={r}>{reasons[r]??r}</li>)}</ul>
    <p>在线检索：{research.online_attempts.map(a=>`${a.source}：${a.status==='ok'?`获得 ${a.external_results??0} 条`:'不可用'}`).join('；')}</p>
    {research.planner_notes?.map((n,i)=><blockquote key={i}><p>{n.observation}</p><p>局限：{n.limitations}</p><small>来源：{n.source_ids.join('、')} · 个人适宜性未确认</small></blockquote>)}
    {research.references.map(s=><details key={s.id}><summary>{s.title} · {s.assessment.disposition==='excluded_from_action'?'已排除行动应用':'参考待核对'}</summary>
      <p>来源 {s.id} · 阅读范围：{s.content_scope??'未知'} · {s.study_types?.join('、')||'类型待核对'}</p>
      <p>人群：{s.population?.label??'未知'}；{s.assessment.reasons.map(r=>reasons[r]??r).join('；')}</p>
      <p>{s.summary}</p>{s.url&&/^https:\/\/(?:pubmed\.ncbi\.nlm\.nih\.gov|europepmc\.org|www\.who\.int|www\.nhs\.uk|www\.cdc\.gov)(?:\/|$)/.test(s.url)&&<a href={s.url} target="_blank" rel="noreferrer">查看来源</a>}
    </details>)}
    <p>来源存在不等于具体建议已获支持；pending 论文不能作为已核对行动证据。</p>
  </section>;
}

import { Fragment } from "react";
import type { Message, KnowledgeSource } from "./api";

const labels: Record<string, string> = {
  get_today_health: "今日健康",
  get_health_trend: "七日趋势",
  get_pet_status: "伙伴状态",
  get_inventory: "金币与背包",
  get_travel_status: "旅行状态",
  get_daily_tasks: "每日任务",
  search_health_knowledge: "健康知识检索",
  get_planning_context: "档案与计划状态",
  propose_plan: "待确认规划需求",
  get_nutrition_summary: "实际饮食记录",
  get_health_insights: "近期记录与数据缺失",
  research_literature: "公开文献检索",
};
export function sourceUrl(source: KnowledgeSource) {
  try {
    const url = new URL(source.url);
    return url.protocol === "https:" &&
      ["www.who.int", "www.cdc.gov", "dg.cnsoc.org", "www.cnsoc.org", "www.nhs.uk", "europepmc.org", "pubmed.ncbi.nlm.nih.gov"].includes(
        url.hostname,
      )
      ? url.href
      : null;
  } catch {
    return null;
  }
}
export function ReplyText({ message }: { message: Message }) {
  const sources = message.sources || [];
  return (
    <p>
      {message.content
        .split(/(\[资料:[a-zA-Z0-9_:.-]+\]|\*\*[^*]+\*\*)/g)
        .map((part, i) => {
          if (part.startsWith("[资料:")) {
            const index = sources.findIndex((s) => s.id === part.slice(4, -1));
            const source = sources[index];
            const url = source && sourceUrl(source);
            return url ? (
              <a
                className="citation"
                key={i}
                href={url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`资料 ${index + 1}：${source.title}`}
              >
                [{index + 1}]
              </a>
            ) : (
              <span key={i}>[引用不可用]</span>
            );
          }
          return part.startsWith("**") && part.endsWith("**") ? (
            <strong key={i}>{part.slice(2, -2)}</strong>
          ) : (
            <Fragment key={i}>{part}</Fragment>
          );
        })}
    </p>
  );
}
export function ChatEvidence({ message }: { message: Message }) {
  const sources = message.sources || [];
  const status = message.evidence_status;
  return (
    <>
      {!!message.tools_used?.length && (
        <div className="used-tools" aria-label="本次使用的工具">
          {message.tools_used.map((t, i) => (
            <span key={i}>
              {labels[t.name] || t.name}
              {t.status === "error" ? " · 失败" : " · 已查询"}
            </span>
          ))}
        </div>
      )}
      {status && !["not_requested", "cited"].includes(status) && (
        <p className="evidence-note" role="status">
          {status === "needs_review" ? "资料解读待核对 · 引用存在不等于结论受到支持" : status === "unavailable"
            ? "知识检索暂不可用"
            : "证据不足或引用未通过核验"}{" "}
          {status === "needs_review" ? "· 个体健康适宜性尚待人工审核" : "· 未展示未经支持的健康建议"}
        </p>
      )}
      {!!sources.length && (
        <details className="sources" open>
          <summary>资料来源（{sources.length}）</summary>
          <ol>
            {sources.map((s) => (
              <li key={s.id}>
                {sourceUrl(s) ? (
                  <a
                    href={sourceUrl(s)!}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {s.title}
                  </a>
                ) : (
                  <span>来源地址不可用</span>
                )}
                <div>
                  {s.organization} · {s.published}
                </div>
                <div>{s.section}</div>
                {s.content_scope && <div>取得范围：{s.content_scope} · {s.full_text_obtained ? "已取得文本，非人工全文审核" : "未取得论文全文"}</div>}
                {s.population && <div>来源人群：{s.population.label ?? "未知，需核对"}</div>}
                {!!s.study_types?.length && <div>研究类型：{s.study_types.join("、")}</div>}
                {s.source_updated_on && <div>来源更新：{s.source_updated_on}</div>}
                {s.doi && <div>DOI：{s.doi}</div>}
                {s.pmid && <div>PMID：{s.pmid}</div>}
                {!!s.limitations?.length && <p>局限：{s.limitations.join("；")}</p>}
                {s.support_review && <p>引用支持与个体适宜性：待人工核对</p>}
                <details>
                  <summary>查看支持片段</summary>
                  <p>{s.excerpt}</p>
                  <small>{s.kb_version}</small>
                </details>
              </li>
            ))}
          </ol>
          <p className="muted">
            一般知识资料，不构成诊断或处方；未记录的数据不能用来推断营养缺乏。
          </p>
        </details>
      )}
    </>
  );
}

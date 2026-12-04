import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { ChatEvidence, ReplyText } from "./ChatEvidence";
import type { KnowledgeSource } from "./api";
const source: KnowledgeSource = {
  id: "cdc-sleep-duration-1",
  title: "About Sleep",
  organization: "CDC",
  url: "https://www.cdc.gov/sleep/about/index.html",
  section: "Getting enough sleep",
  published: "2024-05-15",
  kb_version: "v1",
  excerpt: "18至60岁成人至少7小时。",
};
describe("chat evidence", () => {
  it("links actual source markers and shows supporting excerpts", () => {
    const message = {
      role: "assistant" as const,
      content: "一般资料建议睡眠至少7小时。[资料:cdc-sleep-duration-1]",
      sources: [source],
      tools_used: [{ name: "search_health_knowledge", status: "ok" }],
    };
    render(
      <>
        <ReplyText message={message} />
        <ChatEvidence message={message} />
      </>,
    );
    expect(
      screen.getByRole("link", { name: "资料 1：About Sleep" }),
    ).toHaveAttribute("href", source.url);
    expect(screen.getByText("健康知识检索 · 已查询")).toBeInTheDocument();
    expect(screen.getByText(source.excerpt)).toBeInTheDocument();
  });
  it("does not turn malicious URLs or HTML into executable content", () => {
    const message = {
      role: "assistant" as const,
      content: "<script>alert(1)</script>[资料:cdc-sleep-duration-1]",
      sources: [{ ...source, url: "javascript:alert(1)" }],
    };
    const { container } = render(
      <>
        <ReplyText message={message} />
        <ChatEvidence message={message} />
      </>,
    );
    expect(screen.queryByRole("link")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });
  it("shows missing evidence and tool failure clearly", () => {
    render(
      <ChatEvidence
        message={{
          role: "assistant",
          content: "无法核验",
          evidence_status: "unavailable",
          tools_used: [{ name: "search_health_knowledge", status: "error" }],
        }}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("知识检索暂不可用");
    expect(screen.getByText("健康知识检索 · 失败")).toBeInTheDocument();
  });
  it("renders long paragraphs without clipping text", () => {
    const text = "一般资料与个人记录不同。\n\n".repeat(70);
    const { container } = render(
      <ReplyText message={{ role: "assistant", content: text }} />,
    );
    expect(container.textContent).toBe(text);
  });
});

it('public literature IDs with colons render their verified primary source links',()=>{
 const source={id:'MED:123456',title:'公开综述',organization:'PubMed',url:'https://pubmed.ncbi.nlm.nih.gov/123456/',section:'Abstract',published:'2024',kb_version:'pubmed-v23',excerpt:'摘要仍需核对适用人群'};
 render(<ReplyText message={{role:'assistant',content:'范围待核对 [资料:MED:123456]',sources:[source]}}/>);
 expect(screen.getByRole('link',{name:'资料 1：公开综述'})).toHaveAttribute('href',source.url);
});

it("distinguishes source acquisition and pending semantic support", () => {
  render(<ChatEvidence message={{role:"assistant",content:"待核对的研究解读",evidence_status:"needs_review",
    sources:[{...source,content_scope:"abstract",full_text_obtained:false,population:{label:"成人研究，亚组未核对"},
      study_types:["Systematic Review"],support_review:{issues:["claim_entailment_unverified"],human_health_review:"pending"}}]}}/>);
  expect(screen.getByText(/引用存在不等于结论受到支持/)).toBeInTheDocument();
  expect(screen.getByText(/未取得论文全文/)).toBeInTheDocument();
  expect(screen.getByText(/成人研究，亚组未核对/)).toBeInTheDocument();
  expect(screen.getByText(/Systematic Review/)).toBeInTheDocument();
});

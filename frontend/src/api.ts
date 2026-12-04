let tasksEnabled=false;
export function configureTasks(enabled:boolean){tasksEnabled=enabled;}
function taskKind(path:string,options:RequestInit){
 if(options.method!=='POST')return null;
 if(path==='/chat')return {kind:'chat'};
 if(path==='/planning/rolling/cycles')return {kind:'start_cycle'};
 if(path==='/planning/product/research')return {kind:'research'};
 let match=path.match(/^\/planning\/product\/intakes\/([^/]+)\/confirm$/);
 if(match)return {kind:'intake_confirm',intake_id:match[1]};
 match=path.match(/^\/planning\/rolling\/cycles\/([^/]+)\/(generations|reviews|close)$/);
 if(match)return {kind:match[2]==='generations'?'plan_generate':match[2]==='close'?'close_cycle':'review',plan_id:match[1]};
 return null;
}
async function durableRequest<T>(path:string,options:RequestInit,kind:ReturnType<typeof taskKind>):Promise<T>{
 const bytes=new TextEncoder().encode(path+String(options.body??''));const digest=await crypto.subtle.digest('SHA-256',bytes);
 const storageKey='lucky.task.'+Array.from(new Uint8Array(digest)).map(n=>n.toString(16).padStart(2,'0')).join('');
 let requestKey=sessionStorage.getItem(storageKey);if(!requestKey){requestKey=crypto.randomUUID();sessionStorage.setItem(storageKey,requestKey);}
 const payload={...JSON.parse(String(options.body??'{}')),...(kind&&'plan_id' in kind?{plan_id:kind.plan_id}:{}),...(kind&&'intake_id' in kind?{intake_id:kind.intake_id}:{})};
 const task=await api<{id:string}>('/tasks',{method:'POST',body:JSON.stringify({idempotency_key:requestKey,kind:kind!.kind,payload})});
 const end=Date.now()+240000;
 while(Date.now()<end){
  if(options.signal?.aborted)throw new ApiError('页面请求已停止；持久任务可在任务进度中查询。','TASK_PENDING',202);
  const state=await api<{state:string;result:T|null;error_code:string|null}>('/tasks/'+task.id);
  if(state.error_code==='TASK_ARCHIVED')throw new ApiError('任务明细已归档；请到计划中心查看原计划，勿重复执行。','TASK_ARCHIVED',409);
  if(['succeeded','awaiting_approval','needs_review'].includes(state.state)&&state.result!==null){sessionStorage.removeItem(storageKey);return state.result;}
  if(['failed','cancelled','needs_review'].includes(state.state))throw new ApiError('任务未完成，请在任务进度中核对原任务。',state.error_code??'TASK_FAILED',503);
  await new Promise(resolve=>setTimeout(resolve,750));
 }
 throw new ApiError('任务仍在处理中，稍后可在任务进度中查看；请保留原任务编号。','TASK_PENDING',202);
}
export class ApiError extends Error {
  constructor(
    message: string,
    public code: string,
    public status: number,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const kind=tasksEnabled?taskKind(path,options):null;
  if(kind)return durableRequest<T>(path,options,kind);
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...options,
      headers: { "Content-Type": "application/json", ...options.headers },
      signal: options.signal || AbortSignal.timeout(100000),
    });
  } catch {
    throw new ApiError(
      "连接中断或请求超时，请检查服务后重试。",
      "NETWORK_ERROR",
      0,
    );
  }
  const body = await response.json().catch(() => null);
  if(response.status===401&&document.querySelector('meta[name="lucky-protected"]')){
    sessionStorage.clear();window.location.assign('/access/login');
  }
  if (!response.ok)
    throw new ApiError(
      body?.error?.message || "服务暂时不可用。",
      body?.error?.code || "SERVER_ERROR",
      response.status,
    );
  return body as T;
}
export const post = <T>(path: string, body: unknown) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body) });
export type Pet = {
  id: number;
  name: string;
  species: "cat" | "dog";
  level: number;
  total_xp: number;
  stage: string;
  mood: string;
};
export type Day = {
  date: string;
  steps: number | null;
  active_kcal: number | null;
  sleep_hours: number | null;
  source: "manual" | "demo" | null;
  is_demo: boolean;
  recorded: boolean;
};
export type Summary = { today: string; timezone: string; days: Day[] };
export type KnowledgeSource = {
  id: string;
  title: string;
  organization: string;
  url: string;
  section: string;
  published: string;
  kb_version: string;
  excerpt: string;
  population?: { label?: string; min_age?: number | null; max_age?: number | null } | null;
  study_types?: string[];
  content_scope?: string | null;
  full_text_obtained?: boolean | null;
  full_text_read?: boolean | null;
  review_status?: string | null;
  source_updated_on?: string | null;
  support_review?: { issues: string[]; human_health_review: string } | null;
  doi?: string | null;
  pmid?: string | null;
  pmcid?: string | null;
  limitations?: string[];
};
export type Message = {
  role: "user" | "assistant";
  content: string;
  sources?: KnowledgeSource[];
  tools_used?: { name: string; status: string }[];
  evidence_status?: string;
  actions?: {type:string;intake_id?:string;plan_id?:string}[];
};
export type ChatResult = {
  conversation_id: string;
  reply: string;
  sources?: KnowledgeSource[];
  evidence_status?: string;
  tools_used: { name: string; status: string }[];
  actions?: {type:string;intake_id?:string;plan_id?:string}[];
};
export const showValue = (value: number | null | undefined) =>
  value == null ? "未记录" : value.toLocaleString("zh-CN");

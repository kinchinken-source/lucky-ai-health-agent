import {useEffect,useState} from 'react';
import {api} from './api';
import {PixelIcon} from './ValleyUI';
type Task={id:string;kind:string;state:string;cancel_requested:boolean;error_code:string|null;result?:{plan_id?:string;id?:string;cycle?:{id:string};next_plan_id?:string;reply?:string}};
const states:Record<string,string>={queued:'排队中',running:'正在处理',awaiting_approval:'草稿已就绪 · 等待审批',succeeded:'处理完成',failed:'处理失败',needs_review:'需要核对后继续',cancelled:'已取消'};
const kinds:Record<string,string>={chat:'聊天任务',start_cycle:'创建周期',plan_generate:'生成候选',intake_confirm:'确认需求并规划',review:'周期复盘',close_cycle:'结束并衔接下一周期',research:'文献查询'};
export default function TaskPanel({onOpenPlan}:{onOpenPlan:(id:string)=>void}){
 const [tasks,setTasks]=useState<Task[]>([]),[error,setError]=useState(''),[workerOnline,setWorkerOnline]=useState<boolean|undefined>();
 async function load(){try{const result=await api<{tasks:Task[];worker_online?:boolean}>('/tasks');setWorkerOnline(result.worker_online);setTasks(result.tasks);setError('');}catch(e){setError(e instanceof Error?e.message:'暂时无法读取任务');}}
 useEffect(()=>{void load();const refresh=()=>{if(document.visibilityState!=='hidden')void load();};const timer=setInterval(refresh,1500);document.addEventListener('visibilitychange',refresh);return()=>{clearInterval(timer);document.removeEventListener('visibilitychange',refresh);};},[]);
 const pending=tasks.filter(t=>['queued','running'].includes(t.state));
 return <details className="card task-panel"><summary><PixelIcon name="board" size={16} /> 任务进度 · {pending.length} 项处理中</summary>
  <p>任务已持久保存，可以离开页面后回来查询。草稿就绪后仍需单独审阅和审批。</p>{error&&<p role="alert">{error}</p>}
  {workerOnline===false&&<p role="status">后台处理暂未就绪；已接受任务仍已保存，恢复后继续。请勿重复提交。</p>}<div aria-live="polite">{tasks.slice(0,10).map(t=><article key={t.id} data-task-state={t.state}><p>{kinds[t.kind]??'任务'} · {t.cancel_requested&&t.state==='running'?'正在取消':states[t.state]??t.state}</p>
   {t.error_code==='RESTORE_REVIEW_REQUIRED'&&<p>备份恢复后需要核对原计划与模型请求；不会自动重跑或再次收费。</p>}{t.error_code==='TASK_ARCHIVED'&&<p>任务明细已归档，可直接打开原计划；不会重新执行。</p>}{t.error_code&&<p role="alert">原因：{t.error_code}。请先核对原任务，避免重复提交。</p>}
   {['queued','running'].includes(t.state)&&<button disabled={!!t.cancel_requested} onClick={()=>void api('/tasks/'+t.id+'/cancel',{method:'POST'}).then(load).catch(e=>setError(e.message))}>取消此任务</button>}
   {['failed','cancelled','needs_review'].includes(t.state)&&!['TASK_ARCHIVED','RESTORE_REVIEW_REQUIRED'].includes(t.error_code??'')&&<button onClick={()=>void api('/tasks/'+t.id+'/resume',{method:'POST'}).then(load).catch(e=>setError(e.message))}>恢复原任务</button>}
   {t.result?.reply&&<TaskReply reply={t.result.reply}/>}
   {(t.result?.next_plan_id||t.result?.plan_id||t.result?.cycle?.id||(['start_cycle','plan_generate'].includes(t.kind)&&t.result?.id))&&<button onClick={()=>onOpenPlan(t.result!.next_plan_id??t.result!.plan_id??t.result!.cycle?.id??t.result!.id!)}>打开对应计划</button>}
  </article>)}</div>
 </details>;
}

function TaskReply({reply}:{reply:string}){
 const [open,setOpen]=useState(false);
 return <details onToggle={event=>setOpen(event.currentTarget.open)}>
  <summary>查看已保存回复</summary>
  {open&&<p>{reply}</p>}
 </details>;
}

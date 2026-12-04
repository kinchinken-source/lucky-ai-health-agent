import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

@dataclass
class Settings:
    db_path: Path = ROOT / 'data/lucky.db'
    timezone: str = 'Asia/Shanghai'
    api_key: str = field(default='', repr=False)
    model: str = 'deepseek-flash'
    llm_timeout: float = 45
    agent_timeout: float = 90
    tool_timeout: float = 3
    max_tool_steps: int = 6
    rag_timeout: float = 30

    trace_path: Path | None = None
    preference_tool_guard: bool = True
    memory_enabled: bool = True
    synthetic: bool = False
    synthetic_date: str | None = None
    planning_enabled: bool = False
    planning_demo: bool = False
    planning_rolling_enabled: bool = False
    agent_product_enabled: bool = False
    performance_enabled: bool = False
    performance_run_id: str = 'local'
    performance_workload: str = 'application'
    performance_path: Path | None = None
    concurrency_enabled: bool = False
    agent_concurrency: int = 8
    agent_requests_per_minute: int = 120
    provider_concurrency: int = 4
    admission_queue_size: int = 12
    admission_timeout: float = 2
    db_lock_timeout: float = 2
    db_wal: bool = False
    db_batch_reads: bool = False
    db_connection_cache: bool = True
    db_write_fairness: bool = True
    public_cache_enabled: bool = False
    public_cache_ttl: float = 60
    tasks_enabled: bool = False
    task_queue_size: int = 32
    worker_concurrency: int = 2
    worker_lease_seconds: float = 15
    provider_retries: int = 1
    provider_retry_base: float = .2
    llm_stream_metrics: bool = False
    circuit_enabled: bool = False
    circuit_threshold: int = 3
    circuit_cooldown: float = 2
    task_timeout: float = 180
    context_budget: int = 24000
    context_output_reserve: int = 1600
    context_history_budget: int = 5000
    context_memory_budget: int = 1800
    context_summary_budget: int = 1200
    context_tool_budget: int = 6500

    def __post_init__(self):
        if min(self.agent_concurrency,self.provider_concurrency,self.worker_concurrency,self.task_queue_size)<1 or self.admission_queue_size<0:
            raise ValueError('Concurrency and queue budgets must be bounded positive values')
        if not 0<=self.provider_retries<=2 or not 0<self.db_lock_timeout<=30 or self.worker_lease_seconds<1:
            raise ValueError('Invalid retry, lock or lease budget')
        import math
        budgets=(self.llm_timeout,self.agent_timeout,self.tool_timeout,self.rag_timeout,self.task_timeout,self.admission_timeout,self.public_cache_ttl,self.circuit_cooldown)
        if any(not math.isfinite(v) or not 0<v<=3600 for v in budgets) or not 0<=self.agent_requests_per_minute<=100000:
            raise ValueError('Timeouts and request quotas must be finite and bounded')
        if not 1<=self.circuit_threshold<=20 or not .001<=self.provider_retry_base<=10 or self.worker_lease_seconds>600:
            raise ValueError('Invalid circuit, backoff or lease configuration')
        if self.context_budget < 4000 or self.context_output_reserve < 1600:
            raise ValueError('Context budget/reserve too small')
        if any(v < 256 for v in (self.context_history_budget,self.context_memory_budget,self.context_summary_budget,self.context_tool_budget)):
            raise ValueError('Context section budgets too small')
        if self.synthetic_date:
            from datetime import date
            date.fromisoformat(self.synthetic_date)
            if not self.synthetic:raise ValueError("Clock override requires synthetic environment")
        if self.synthetic:
            # Synthetic services must never point at the product DB or knowledge directories.
            resolved=self.db_path.resolve()
            if resolved == (ROOT/'data/lucky.db').resolve() or (ROOT/'data').resolve() in resolved.parents:
                raise ValueError('Synthetic environment requires an isolated database outside data/')

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / '.env', override=False)
        path = Path(os.getenv('LUCKY_DB_PATH', 'data/lucky.db'))
        timezone = os.getenv('LUCKY_TIMEZONE', 'Asia/Shanghai')
        ZoneInfo(timezone)
        return cls(db_path=path if path.is_absolute() else ROOT / path,
                   timezone=timezone, api_key=os.getenv('DEEPSEEK_API_KEY', ''),
                   model=os.getenv('DEEPSEEK_MODEL') or 'deepseek-flash',
                   llm_timeout=float(os.getenv('LUCKY_LLM_TIMEOUT', '45')),
                   tool_timeout=float(os.getenv('LUCKY_TOOL_TIMEOUT','3')),
                   agent_timeout=float(os.getenv('LUCKY_AGENT_TIMEOUT', '90')),
                   rag_timeout=float(os.getenv('LUCKY_RAG_TIMEOUT','30')),
                   trace_path=Path(os.environ['LUCKY_TRACE_PATH']) if os.getenv('LUCKY_TRACE_PATH') else None,
                   preference_tool_guard=os.getenv('LUCKY_PREFERENCE_TOOL_GUARD','1')=='1',
                   memory_enabled=os.getenv('LUCKY_MEMORY_ENABLED','1')=='1',
                   synthetic=os.getenv('LUCKY_SYNTHETIC','0')=='1',
                   synthetic_date=os.getenv('LUCKY_SYNTHETIC_DATE') or None,
                   planning_enabled=os.getenv('LUCKY_PLANNING_ENABLED','0')=='1',
                   planning_demo=os.getenv('LUCKY_PLANNING_DEMO','0')=='1',
                    planning_rolling_enabled=os.getenv('LUCKY_PLANNING_ROLLING_ENABLED','0')=='1',
                   agent_product_enabled=os.getenv('LUCKY_AGENT_PRODUCT_ENABLED','0')=='1',
                   performance_enabled=os.getenv('LUCKY_PERFORMANCE_ENABLED','0')=='1',
                   performance_run_id=os.getenv('LUCKY_PERFORMANCE_RUN_ID','local'),
                   performance_workload=os.getenv('LUCKY_PERFORMANCE_WORKLOAD','application'),
                   performance_path=Path(os.environ['LUCKY_PERFORMANCE_PATH']) if os.getenv('LUCKY_PERFORMANCE_PATH') else None,
                   concurrency_enabled=os.getenv('LUCKY_CONCURRENCY_ENABLED','0')=='1',
                   agent_concurrency=int(os.getenv('LUCKY_AGENT_CONCURRENCY','8')),
                   agent_requests_per_minute=int(os.getenv('LUCKY_AGENT_REQUESTS_PER_MINUTE','120')),
                   provider_concurrency=int(os.getenv('LUCKY_PROVIDER_CONCURRENCY','4')),
                   admission_queue_size=int(os.getenv('LUCKY_ADMISSION_QUEUE_SIZE','12')),
                   admission_timeout=float(os.getenv('LUCKY_ADMISSION_TIMEOUT','2')),
                   db_lock_timeout=float(os.getenv('LUCKY_DB_LOCK_TIMEOUT','2')),
                   db_wal=os.getenv('LUCKY_DB_WAL','0')=='1',
                   db_connection_cache=os.getenv('LUCKY_DB_CONNECTION_CACHE','1')=='1',
                   db_write_fairness=os.getenv('LUCKY_DB_WRITE_FAIRNESS','1')=='1',
                   db_batch_reads=os.getenv('LUCKY_DB_BATCH_READS','0')=='1',
                   public_cache_enabled=os.getenv('LUCKY_PUBLIC_CACHE_ENABLED','0')=='1',
                   public_cache_ttl=float(os.getenv('LUCKY_PUBLIC_CACHE_TTL','60')),
                   tasks_enabled=os.getenv('LUCKY_TASKS_ENABLED','0')=='1',
                   task_queue_size=int(os.getenv('LUCKY_TASK_QUEUE_SIZE','32')),
                   worker_concurrency=int(os.getenv('LUCKY_WORKER_CONCURRENCY','2')),
                   worker_lease_seconds=float(os.getenv('LUCKY_WORKER_LEASE_SECONDS','15')),
                   provider_retries=int(os.getenv('LUCKY_PROVIDER_RETRIES','1')),
                   provider_retry_base=float(os.getenv('LUCKY_PROVIDER_RETRY_BASE','.2')),
                   llm_stream_metrics=os.getenv('LUCKY_LLM_STREAM_METRICS','0')=='1',
                   circuit_enabled=os.getenv('LUCKY_CIRCUIT_ENABLED','0')=='1',
                   circuit_threshold=int(os.getenv('LUCKY_CIRCUIT_THRESHOLD','3')),
                   circuit_cooldown=float(os.getenv('LUCKY_CIRCUIT_COOLDOWN','2')),
                   task_timeout=float(os.getenv('LUCKY_TASK_TIMEOUT','180')),
                   context_budget=int(os.getenv('LUCKY_CONTEXT_BUDGET','24000')),
                   context_history_budget=int(os.getenv('LUCKY_CONTEXT_HISTORY_BUDGET','5000')),
                   context_memory_budget=int(os.getenv('LUCKY_CONTEXT_MEMORY_BUDGET','1800')),
                   context_summary_budget=int(os.getenv('LUCKY_CONTEXT_SUMMARY_BUDGET','1200')),
                   context_tool_budget=int(os.getenv('LUCKY_CONTEXT_TOOL_BUDGET','6500')))

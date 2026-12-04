from pathlib import Path
from dataclasses import dataclass
import json,os,stat
from backend.config import ROOT

VERSION='2.7.0'
@dataclass(frozen=True)
class ReleaseConfig:
    root:Path
    instance_id:str
    port:int
    source:Path
    python:Path
    frontend:Path
    rag:Path
    synthetic:bool=False
    fake:bool=False
    @classmethod
    def read(cls,root):
        root=Path(root).resolve();p=root/'instance.json'
        if not p.is_file() or p.is_symlink():raise ValueError('A managed Lucky instance is required')
        d=json.loads(p.read_text());required={'schema':1,'product':'lucky-private-instance'}
        if any(d.get(k)!=v for k,v in required.items()):raise ValueError('Unknown instance configuration')
        if root==(ROOT/'data').resolve() or (ROOT/'data').resolve() in root.parents or root==ROOT or ROOT in root.parents:
            raise ValueError('Instance data must be outside the project and product data')
        if root.stat().st_mode & 0o077:raise ValueError('Instance directory must be private (0700)')
        if not 1024<=d['port']<=65535:raise ValueError('Unprivileged dedicated port required')
        # Data paths are fixed under this root, never arbitrary paths in config.
        for name in ('data','logs','backups','private'):
            target=root/name
            if target.is_symlink():raise ValueError('Instance data paths may not be symlinks')
            target.mkdir(exist_ok=True,mode=0o700)
        value=cls(root,d['instance_id'],d['port'],Path(d['source']).resolve(),Path(d['python']),Path(d['frontend']).resolve(),Path(d['rag']).resolve(),bool(d.get('synthetic')),bool(d.get('fake')))
        for target in (value.db,value.checkpoint,value.access):
            if target.is_symlink():raise ValueError('Database paths may not be symlinks')
        if value.fake and not value.synthetic:raise ValueError('Fake Provider is restricted to synthetic test instances')
        return value
    @property
    def origins(self):return {f'http://127.0.0.1:{self.port}',f'http://localhost:{self.port}'}
    @property
    def cookie(self):return 'lucky_'+self.instance_id.replace('-','')[:16]
    @property
    def db(self):return self.root/'data/business.sqlite'
    @property
    def checkpoint(self):return self.db.with_suffix('.checkpoints.sqlite')
    @property
    def access(self):return self.root/'private/access.sqlite'

def settings(cfg):
    from dataclasses import replace
    from backend.config import Settings
    os.environ.update(LUCKY_DB_PATH=str(cfg.db),LUCKY_RAG_INDEX_DIR=str(cfg.rag),
        LUCKY_SYNTHETIC='1' if cfg.synthetic else '0',
        LUCKY_SYNTHETIC_DATE='2026-11-14' if cfg.synthetic else '',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false',PYTHONDONTWRITEBYTECODE='1')
    # The knowledge index is public, but its override is deliberately opt-in.
    # corpus.config() verifies the same dedicated root for protected instances.
    os.environ['LUCKY_PROTECTED_ROOT']=str(cfg.root)
    return replace(Settings.from_env(),synthetic=cfg.synthetic,synthetic_date='2026-11-14' if cfg.synthetic else None,
        db_path=cfg.db,planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,
        planning_demo=False,tasks_enabled=True,concurrency_enabled=True,worker_concurrency=1,
        agent_concurrency=3,provider_concurrency=2,task_queue_size=12,agent_requests_per_minute=30,
        worker_lease_seconds=15,llm_timeout=90,agent_timeout=210,tool_timeout=30,rag_timeout=45,task_timeout=240,
        context_budget=48000,context_tool_budget=16000,llm_stream_metrics=True,
        db_batch_reads=True,public_cache_enabled=True,performance_enabled=True,performance_run_id='private-v27',
        performance_workload='application',performance_path=cfg.root/'logs/metrics.jsonl',
        trace_path=cfg.root/'logs/api.trace.jsonl')

"""Explicit one-time download of pinned public BAAI models; inference is offline."""
import os,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['HF_HUB_DISABLE_XET']='1'
from huggingface_hub import snapshot_download,list_repo_files
from backend.rag.corpus import config
cfg=config()
for spec in (cfg.embedding,cfg.reranker):
    files=list_repo_files(spec.model,revision=spec.revision)
    weights='model.safetensors' if 'model.safetensors' in files else 'pytorch_model.bin'
    path=snapshot_download(spec.model,revision=spec.revision,allow_patterns=[weights,'*.json','vocab.txt','sentencepiece.bpe.model','*.model','1_Pooling/*'],max_workers=2)
    print(json.dumps(dict(model=spec.model,revision=spec.revision,path=path)),flush=True)

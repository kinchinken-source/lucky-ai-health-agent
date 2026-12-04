"""Run: .venv/bin/python scripts/build-knowledge.py (offline after prepare)."""
import os,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',ANONYMIZED_TELEMETRY='False',TOKENIZERS_PARALLELISM='false')
from backend.rag.engine import Engine
engine=Engine(build=True)
print((engine.path/'manifest.json').read_text())

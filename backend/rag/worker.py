"""Private JSON-lines worker. stdout is protocol-only; no user query logs."""
import contextlib
import json
import sys

def main():
    engine=None
    for line in sys.stdin:
        try:
            request=json.loads(line);query=request['query']
            with contextlib.redirect_stdout(sys.stderr):
                if engine is None:
                    from backend.rag.engine import Engine
                    engine=Engine()
                result=engine.search(query,method=request.get('method','vector'),profile=request.get('profile'))
            result.pop('candidates',None)
        except Exception:
            result={'status':'unavailable','evidence':[],'error':{'code':'KNOWLEDGE_UNAVAILABLE','message':'本地知识库或模型尚未准备好，请检查构建状态。'}}
        print(json.dumps(result,ensure_ascii=False),flush=True)
if __name__=='__main__':main()

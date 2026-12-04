import os,asyncio,signal
from backend.release.config import ReleaseConfig
from backend.release.runtime import create_core
from backend.tasks.worker import Worker

def main():
    cfg=ReleaseConfig.read(os.environ['LUCKY_INSTANCE_ROOT']);app=create_core(cfg);worker=Worker(app,app.state.tasks)
    loop=asyncio.new_event_loop();asyncio.set_event_loop(loop)
    for sig in (signal.SIGTERM,signal.SIGINT):loop.add_signal_handler(sig,worker.stop.set)
    try:loop.run_until_complete(worker.run())
    finally:loop.close()
if __name__=='__main__':main()

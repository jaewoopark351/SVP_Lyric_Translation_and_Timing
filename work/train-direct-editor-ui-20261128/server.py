"""Bound lifetime of a loopback-only, isolated GUI instance for browser testing."""
from pathlib import Path
import os
import sys
import socket
import time
import json
root=Path(__file__).resolve().parents[2]
folder=Path(__file__).resolve().parent
sys.path.insert(0,str(root))
os.environ.update(GRADIO_TEMP_DIR=str(folder/'work/gradio_cache'),GRADIO_ANALYTICS_ENABLED='False')
from svp_alignment.jobs.manager import JobManager
from svp_alignment.ui.gradio_app import build_app
app=build_app(manager=JobManager(root=folder))
with socket.socket() as probe:
    probe.bind(('127.0.0.1',0))
    port=probe.getsockname()[1]
try:
    _,url,_=app.launch(server_name='127.0.0.1', server_port=port, prevent_thread_lock=True,
                       share=False, inbrowser=False, allowed_paths=[], show_error=False, strict_cors=True,quiet=True)
    (folder/'service.json').write_text(json.dumps(dict(pid=os.getpid(),url=url)),encoding='utf-8')
    print(url,flush=True)
    expires=time.monotonic()+1400
    while time.monotonic()<expires and not (folder/'stop').exists():
        time.sleep(1)
finally:
    app.close()


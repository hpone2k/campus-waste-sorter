"""Run the fixed-label model behind the dashboard photo handler for an isolated replay."""
import argparse,sys
from pathlib import Path
from threading import Lock
from http.server import HTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from vision import server
from vision.confidence import category_thresholds
from vision.closedset.detector import WasteDetector
from vision.closedset.network import MODEL_NAME
MODEL_VERSION = "closedset-four-2026-11-28"
class PhotoHandler(server.Handler):
    threshold_parser = staticmethod(category_thresholds)

    def do_POST(self):
        if self.path!='/api/detect':return self.reply(404,{'error':'Photo evaluation only'})
        super().do_POST()
    def do_GET(self):
        if self.path!='/api/health':return self.reply(404,{'error':'Photo evaluation only'})
        super().do_GET()
    def log_request(self,code='-',size='-'):
        if code!=200:super().log_request(code,size)

class EvaluationServer(HTTPServer):
    # Every photo uses the same GPU. Keep its inference thread and queue concurrent evaluators.
    request_queue_size = 32

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=8766);args=parser.parse_args()
    server.MODEL_NAME=MODEL_NAME;server.MODEL_VERSION=MODEL_VERSION
    server.LOCAL_HOSTS={f'127.0.0.1:{args.port}',f'localhost:{args.port}'}
    with EvaluationServer(('127.0.0.1',args.port),PhotoHandler) as httpd:
        httpd.frame_slot=Lock();httpd.detector=WasteDetector();print(MODEL_NAME,'ready',flush=True)
        httpd.serve_forever()

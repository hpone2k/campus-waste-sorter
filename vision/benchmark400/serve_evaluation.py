"""Run the dashboard's image endpoint on a separate loopback port for a repeatable comparison."""

import argparse
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server
from model import WasteDetector


class PhotoHandler(server.Handler):
    def do_POST(self):
        if self.path != "/api/detect":
            return self.reply(404, {"error": "Use /api/detect on the evaluation service."})
        super().do_POST()

    def do_GET(self):
        if self.path != "/api/health":
            return self.reply(404, {"error": "Use /api/health on the evaluation service."})
        super().do_GET()

    def log_request(self, code="-", size="-"):
        if code != 200:
            super().log_request(code, size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument("--legacy", action="store_true", help="Use the previous YOLOE/ResNet sorting pipeline")
    modes.add_argument("--semantic", action="store_true", help="Use the archived SigLIP 2/YOLOE comparison")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    server.LOCAL_HOSTS = {f"127.0.0.1:{args.port}", f"localhost:{args.port}"}
    with ThreadingHTTPServer(("127.0.0.1", args.port), PhotoHandler) as httpd:
        httpd.frame_slot = Lock()
        if args.legacy or args.semantic:
            from archived_openvocab import WasteDetector as ArchivedDetector, category_thresholds
            PhotoHandler.threshold_parser = staticmethod(category_thresholds)
            server.MODEL_NAME = "YOLOE-26s + ResNet-18" if args.legacy else "SigLIP 2 B/16 waste classifier + YOLOE-26s localization"
            server.MODEL_VERSION = "archived-yoloe-resnet" if args.legacy else "archived-siglip-yoloe"
            detector_factory = partial(ArchivedDetector, legacy=args.legacy)
        else:
            detector_factory = WasteDetector
        with server.InferenceWorker(detector_factory) as worker:
            httpd.detector = worker
            print(f"{server.MODEL_NAME} ready on 127.0.0.1:{args.port}", flush=True)
            httpd.serve_forever()

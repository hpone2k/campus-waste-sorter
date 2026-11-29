"""Serve the field candidate on an independent loopback port with the production photo handler."""

import argparse
from threading import Lock

from vision import server
from vision.closedset.serve_evaluation import EvaluationServer, PhotoHandler
from .candidate import MODEL_NAME, MODEL_VERSION, WasteDetector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8773)
    port = parser.parse_args().port
    server.MODEL_NAME, server.MODEL_VERSION = MODEL_NAME, MODEL_VERSION
    server.LOCAL_HOSTS = {f"127.0.0.1:{port}", f"localhost:{port}"}
    with EvaluationServer(("127.0.0.1", port), PhotoHandler) as app:
        app.frame_slot = Lock()
        app.detector = WasteDetector()
        print(MODEL_VERSION, "ready on", port, flush=True)
        app.serve_forever()


if __name__ == "__main__":
    main()

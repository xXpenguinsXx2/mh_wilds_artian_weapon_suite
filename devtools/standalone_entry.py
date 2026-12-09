"""Native entry point; no developer editor is shipped in standalone builds."""

import multiprocessing
import os
import sys


def main():
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    if sys.argv[1:] == ["--smoke-test"]:
        import socket
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        def reject_network(*args, **kwargs):
            raise RuntimeError("Network access attempted during offline packaging smoke test.")

        with TemporaryDirectory(prefix="artian-ocr-") as cache, patch.dict(
            os.environ, {
                "PADDLE_PDX_CACHE_HOME": cache, "HF_HUB_OFFLINE": "1", "ARTIAN_SMOKE_ROOT": cache,
            }
        ), patch.object(socket.socket, "connect", reject_network):
            from src.skill_reroller.packaged_smoke import run

            run()
    elif sys.argv[1:]:
        raise SystemExit("Supported argument: --smoke-test")
    else:
        import flet as ft
        from src.skill_reroller import create_app
        from src.skill_reroller.maintenance import app_lock

        with app_lock().acquire(timeout=0):
            ft.app(create_app)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

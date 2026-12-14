"""Run one local image phase per interpreter; exchange files, never pixel arrays."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from upscaler import image_work

_PHASES = {"prepare": image_work.prepare, "postprocess": image_work.postprocess}
_CHILD_SLOT = threading.Semaphore(1)
_TIMEOUT = 1800


def run_image_phase(
    phase: str,
    directory: Path,
    isolated: bool,
    check_cancel: Callable[[], None] | None = None,
    **params: Any,
) -> dict[str, Any]:
    if not isolated:
        return _PHASES[phase](directory, **params)
    (directory / "request.json").write_text(json.dumps(params))
    while not _CHILD_SLOT.acquire(timeout=0.25):
        if check_cancel:
            check_cancel()
    try:
        if check_cancel:
            check_cancel()
        with subprocess.Popen(
            [sys.executable, "-m", "upscaler.image_runner", phase, str(directory)],
            cwd=Path(__file__).resolve().parents[1],
            env={
                key: os.environ[key]
                for key in ("PATH", "LD_LIBRARY_PATH", "SYSTEMROOT")
                if key in os.environ
            },
            stdin=subprocess.DEVNULL,
        ) as child:
            deadline = time.monotonic() + _TIMEOUT
            try:
                while True:
                    try:
                        status = child.wait(timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        if check_cancel:
                            check_cancel()
                        if time.monotonic() >= deadline:
                            raise image_work.ImageWorkError(
                                f"{phase} image worker timed out"
                            )
            finally:
                if child.poll() is None:
                    child.kill()
        if status:
            raise image_work.ImageWorkError(
                f"{phase} image worker exited with status {status}"
            )
    finally:
        _CHILD_SLOT.release()
    reply = json.loads((directory / "reply.json").read_text())
    if "error" in reply:
        raise image_work.ImageWorkError(reply["error"])
    return reply["result"]


def main(phase: str, directory: Path) -> None:
    params = json.loads((directory / "request.json").read_text())
    try:
        reply = {"result": _PHASES[phase](directory, **params)}
    except image_work.ImageWorkError as exc:
        reply = {"error": str(exc)}
    (directory / "reply.json").write_text(json.dumps(reply))


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))

"""Own the Playwright driver and its browser children for the lifetime of a command."""
from contextlib import contextmanager
import os
import signal
import subprocess


@contextmanager
def playwright_process(command, **options):
    with subprocess.Popen(command, start_new_session=os.name != "nt", **options) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    try:
                        subprocess.run(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            capture_output=True, timeout=10, check=False,
                        )
                    finally:
                        process.kill()
                else:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

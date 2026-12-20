import asyncio
from array import array
import math
import signal
import subprocess
import sys

from .desktop import FocusGuard, copy_text, paste


MAX_SECONDS = 300


def stop_process(process, sig):
    if process.returncode is None:
        try:
            process.send_signal(sig)
        except ProcessLookupError:
            pass


class Dictation:
    def __init__(self, decode, publish):
        self.decode = decode
        self.publish = publish
        self.phase = "idle"
        self.transition = asyncio.Lock()
        self.process = None
        self.task = None
        self.pending = ""

    def update(self, phase, **values):
        self.phase = phase
        self.publish({"state": phase, **values})

    async def press(self):
        async with self.transition:
            if self.task and not self.task.done():
                return self.phase
            focus = FocusGuard()
            await focus.start()
            try:
                self.process = await asyncio.create_subprocess_exec(
                    "pw-record", "--raw", "--rate", "16000", "--channels", "1",
                    "--format", "s16", "--latency", "20ms", "-",
                    stdin=subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                )
            except OSError as exc:
                focus.close()
                self.update("error", message=str(exc))
                raise
            self.update("recording", level=0)
            self.task = asyncio.create_task(self.record(focus, self.process))
            return "recording"

    async def release(self):
        async with self.transition:
            if self.phase == "recording":
                self.update("processing")
                stop_process(self.process, signal.SIGTERM)
            elif self.phase != "processing":
                return self.phase
            task = self.task
            kill_timer = asyncio.get_running_loop().call_later(2, stop_process, self.process, signal.SIGKILL)
        try:
            return await asyncio.shield(task)
        finally:
            kill_timer.cancel()

    async def read_audio(self, stream):
        data = bytearray()
        next_level = 0.0
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(MAX_SECONDS):
            while block := await stream.read(3200):
                data.extend(block)
                if len(data) > MAX_SECONDS * 32000:
                    raise TimeoutError
                now = loop.time()
                if self.phase == "recording" and now >= next_level and len(block) >= 2:
                    samples = array("h", block[:len(block) // 2 * 2])
                    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
                    self.update("recording", level=round(min(1.0, rms / 6500), 3))
                    next_level = now + 0.06
        return data

    async def record(self, focus, process):
        try:
            data = await self.read_audio(process.stdout)
            code = await process.wait()
            # pw-record exits with 1 on an orderly SIGTERM, too.
            if self.phase != "processing" or code not in (0, 1, -signal.SIGTERM):
                raise RuntimeError(f"Microphone capture stopped (pw-record exit {code}).")
            if not any(data):
                raise ValueError("No audio captured.")
            text = await self.decode(data, sys.byteorder)
            if not text:
                raise ValueError("No speech recognized.")
            self.pending = text
            try:
                inserted = await asyncio.to_thread(paste, focus, text)
            except (OSError, subprocess.SubprocessError):
                inserted = False
            if inserted:
                self.pending = ""
            self.update("pasted" if inserted else "copy")
        except TimeoutError:
            self.update("error", message="Recording reached the five-minute limit.")
        except (OSError, ValueError, RuntimeError) as exc:
            self.update("error", message=str(exc))
        finally:
            focus.close()
            stop_process(process, signal.SIGKILL)
            await process.wait()
        return self.phase

    async def copy(self):
        async with self.transition:
            if self.task and not self.task.done():
                raise ValueError("Dictation is busy.")
            if not self.pending:
                raise ValueError("No transcript is waiting to be copied.")
            try:
                await asyncio.to_thread(copy_text, self.pending)
            except (OSError, subprocess.SubprocessError) as exc:
                self.update("copy", message="Copy failed · Retry")
                raise RuntimeError("Could not copy the transcript.") from exc
            self.pending = ""
            self.update("copied")
            return "copied"

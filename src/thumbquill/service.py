import asyncio
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import wave

from .live import Dictation
from .recognition import transcribe


def socket_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "thumbquill" / "control.sock"


def request(message: dict) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        try:
            connection.connect(str(socket_path()))
        except (FileNotFoundError, ConnectionRefusedError) as exc:
            raise RuntimeError("Thumbquill is offline. Start it with 'thumbquill serve'.") from exc
        connection.sendall(json.dumps(message).encode() + b"\n")
        with connection.makefile("rb") as stream:
            reply = json.load(stream)
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["result"]


def packet(message):
    return json.dumps(message).encode() + b"\n"


class Worker:
    def __init__(self, session):
        self.session = session
        self.model_lock = asyncio.Lock()
        self.watchers = set()
        self.latest = {"state": "idle"}
        self.live = Dictation(self.decode, self.publish)

    async def decode(self, source, byteorder="little"):
        async with self.model_lock:
            return await asyncio.to_thread(transcribe, self.session, source, byteorder)

    def publish(self, state):
        self.latest = state
        data = packet(state)
        for writer in self.watchers.copy():
            if writer.is_closing() or writer.transport.get_write_buffer_size() > 65536:
                self.watchers.discard(writer)
                writer.close()
            else:
                writer.write(data)

    async def command(self, message):
        match message.get("command"):
            case "status":
                return "ready"
            case "transcribe":
                return await self.decode(Path(message["path"]))
            case "press":
                return await self.live.press()
            case "release":
                result = await self.live.release()
                if result == "error":
                    raise RuntimeError(self.latest["message"])
                return result
            case "copy":
                return await self.live.copy()
            case _:
                raise ValueError("Unknown command.")

    async def handle(self, reader, writer):
        watching = False
        try:
            while True:
                line = await reader.readline() if watching else await asyncio.wait_for(reader.readline(), 5)
                if not line:
                    break
                try:
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError("Expected a JSON object.")
                    if message.get("command") == "watch":
                        watching = True
                        self.watchers.add(writer)
                        writer.write(packet(self.latest))
                    else:
                        result = await self.command(message)
                        writer.write(packet({"result": result}))
                except (EOFError, KeyError, OSError, RuntimeError, TypeError, ValueError, wave.Error) as exc:
                    writer.write(packet({"error": str(exc)}))
                await writer.drain()
                if not watching:
                    break
        except (ConnectionError, TimeoutError, ValueError):
            pass
        finally:
            self.watchers.discard(writer)
            writer.close()


async def run_worker(path, session, device):
    worker = Worker(session)
    server = await asyncio.start_unix_server(worker.handle, path=path, limit=16384)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stopping.set)
    try:
        print(f"Thumbquill ready on {device}", flush=True)
        await stopping.wait()
    finally:
        # asyncio.run cancels open clients (including the overlay subscription).
        server.close()
        loop.remove_signal_handler(signal.SIGTERM)


def serve(weights: Path):
    if not weights.is_file():
        raise ValueError(f"Missing Cohere weights at {weights}. Pass --model PATH to select a local GGUF.")
    path = socket_path()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    # Only the process holding the lock may replace a stale socket after a crash.
    with (path.parent / "service.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Thumbquill is already running.") from exc

        import transcribe_cpp
        transcribe_cpp.set_log_callback(None)
        with transcribe_cpp.Model(weights, backend="vulkan") as model, model.session() as session:
            path.unlink(missing_ok=True)
            try:
                asyncio.run(run_worker(path, session, model.device.description))
            finally:
                path.unlink(missing_ok=True)

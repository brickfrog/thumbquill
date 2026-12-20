#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["transcribe-cpp==0.6.0"]
# ///
"""Compare Tacita dictation and Cohere Transcribe 2 on ten readings from one mic."""

import argparse
from array import array
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import wave


PROMPTS = (
    "Give me the short version, then walk me through the part you’re least sure about.",
    "Why does Tacita paste into Slack but skip the ChatGPT window?",
    "Check whether Solaar sees my MX Master 4 after I unplug the receiver.",
    "I’m using niri on Wayland. Could the clipboard be losing focus?",
    "Compare fifteen samples. Sorry, fifty samples, split into two groups.",
    "Don’t restart the service until you’ve saved the log.",
    "Open config dot toml and look for the line that sets the default microphone.",
    "The first run took 1.8 seconds and the second took 0.9. How much faster was it?",
    "If the test passes on my machine but fails in CI, what would you check first?",
    "I think it’s the audio driver, but I might be wrong. What evidence would change your mind?",
)
MODEL_NAME = "cohere-transcribe-2.0-Q8_0.gguf"
MODEL_SHA = "5541edf296d1c2eac72aa299d653ad750dc1161c8986e1a3df560c3f1507d9ca"
MODEL_URL = ("https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf/resolve/"
             f"c5ee570b152bafdede71a08da15a10526d889209/{MODEL_NAME}?download=true")


def xdg(variable, fallback):
    return Path(os.environ.get(variable) or Path.home() / fallback)


def cohere_weights():
    folder = xdg("XDG_CACHE_HOME", ".cache") / "voice-compare"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MODEL_NAME
    if path.exists():
        return path
    print("Downloading the full Cohere Q8 model (2.35 GB, one time).", flush=True)
    with tempfile.NamedTemporaryFile(dir=folder) as download:
        subprocess.run(["curl", "-fL", "--retry", "2", "-o", download.name, MODEL_URL], check=True)
        if hashlib.file_digest(download, "sha256").hexdigest() != MODEL_SHA:
            raise ValueError("Cohere model download failed its checksum.")
        # Link the verified download atomically; another run may have finished first.
        try:
            os.link(download.name, path)
        except FileExistsError:
            pass
    return path


def wait_for(probe, process, log, timeout, message):
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(0.02)
    raise RuntimeError(f"{message}\n{log.read_text(errors='replace')[-1200:]}")


@contextmanager
def private_tacita(work):
    models = xdg("XDG_DATA_HOME", ".local/share") / "tacita/models"
    if not models.is_dir():
        raise RuntimeError(f"Tacita models are missing from {models}.")
    data = work / "data/tacita"
    data.mkdir(parents=True)
    (data / "models").symlink_to(models, target_is_directory=True)
    config = work / "config.toml"
    config.write_text('[kws]\nenabled = false\n[dictation]\nkeep_history = false\n'
                      'save_audio = true\n[exec]\nauto_submit = ""\n')
    env = os.environ.copy()
    runtime = xdg("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("PULSE_SERVER", f"unix:{runtime}/pulse/native")
    env.setdefault("PIPEWIRE_RUNTIME_DIR", str(runtime))
    env.update(XDG_RUNTIME_DIR=str(work), XDG_DATA_HOME=str(data.parent),
               XDG_STATE_HOME=str(work / "state"), XDG_CONFIG_HOME=str(work / "config"),
               XDG_CACHE_HOME=str(work / "cache"), TACITA_CONFIG=str(config))
    log = work / "tacita.log"
    with log.open("w") as output:
        proc = subprocess.Popen(["tacita", "run", "--dry-run", "--no-ui"], env=env,
                                stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            wait_for(lambda: "tacita daemon ready" in log.read_text(errors="replace"),
                     proc, log, 60, "The comparison copy of Tacita could not start.")
            yield env, proc, log, data / "testset"
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def tacita_cmd(env, *args):
    result = subprocess.run(["tacita", *args], env=env, capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"Tacita {' '.join(args)} failed.")
    return result.stdout


def record(tacita, prompt):
    env, proc, log, samples = tacita
    index = samples / "testset.jsonl"
    offset = index.stat().st_size if index.exists() else 0

    def saved_record():
        if index.exists():
            with index.open("rb") as stream:
                stream.seek(offset)
                line = stream.readline()
                if line.endswith(b"\n"):
                    return json.loads(line)

    def state():
        return json.loads(tacita_cmd(env, "status", "--json"))["daemon"]["state"]

    wait_for(lambda: state() == "IDLE", proc, log, 10, "Tacita did not become idle.")
    tacita_cmd(env, "ctl", "ptt")
    wait_for(lambda: state() == "LISTENING", proc, log, 12, "Tacita could not open the microphone.")
    print(f"Recording. Say this sentence out loud:\n\n  “{prompt}”\n")
    input("When you finish speaking, press Enter to stop recording. ")
    stopped = time.perf_counter()
    tacita_cmd(env, "ctl", "ptt-stop")
    rec = wait_for(saved_record, proc, log, 45, "Tacita did not save the recording.")
    elapsed = time.perf_counter() - stopped
    return rec, samples / rec["wav"], round(elapsed, 3)


def read_pcm(path):
    with wave.open(str(path)) as wav:
        if (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) != (1, 16000, 2):
            raise ValueError("Expected a mono, 16 kHz, 16-bit Tacita WAV.")
        samples = array("h", wav.readframes(wav.getnframes()))
    if sys.byteorder != "little":
        samples.byteswap()
    return array("f", (s / 32768 for s in samples))


def cohere_text(session, pcm):
    return session.run(pcm, language="en", transcript_style="clean", timestamps="none").text.strip()


def checkpoint(path, report):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def quiz(tacita, session, report, path):
    for number, prompt in enumerate(PROMPTS, 1):
        while True:
            print(f"\nSample {number} of {len(PROMPTS)}")
            input("Press Enter to start recording. The sentence will appear when the mic is ready. ")
            rec, wav, tacita_s = record(tacita, prompt)
            pcm = read_pcm(wav)
            wav.unlink()
            start = time.perf_counter()
            cohere = cohere_text(session, pcm)
            cohere_s = round(time.perf_counter() - start, 3)
            print(f"  Tacita   {rec['pasted'] or '(empty)'}\n  Cohere   {cohere or '(empty)'}")
            answer = input("Press Enter if you read the sentence as shown. If you said something different, "
                           "type those words or enter /redo to try again. ").strip()
            if answer.lower() != "/redo":
                break
        report["samples"].append(dict(number=number, prompt=prompt, reference=answer or prompt,
                                      tacita=rec["pasted"], cohere=cohere,
                                      audio_seconds=round(rec["seconds"], 3),
                                      tacita_stop_to_saved_seconds=tacita_s,
                                      cohere_decode_seconds=cohere_s))
        checkpoint(path, report)


def load_cohere_runtime():
    # The Vulkan loader prints its device inventory to fd 2 during import,
    # before the Python logging callback can be installed.
    sys.stderr.flush()
    with tempfile.TemporaryFile() as startup_log, os.fdopen(os.dup(2), "wb") as terminal:
        os.dup2(startup_log.fileno(), 2)
        try:
            import transcribe_cpp
            transcribe_cpp.set_log_callback(None)
        except Exception:
            startup_log.seek(0)
            shutil.copyfileobj(startup_log, terminal)
            raise
        finally:
            os.dup2(terminal.fileno(), 2)
    return transcribe_cpp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path,
                        default=xdg("XDG_STATE_HOME", ".local/state") / "voice-compare",
                        help="parent directory for timestamped reports")
    args = parser.parse_args()
    if not shutil.which("tacita"):
        parser.exit(1, "Could not find tacita on PATH.\n")
    weights = cohere_weights()
    print("Loading Tacita and Cohere Transcribe 2…", flush=True)
    transcribe_cpp = load_cohere_runtime()
    version = subprocess.check_output(["tacita", "--version"], text=True).strip().splitlines()[0]
    with tempfile.TemporaryDirectory(prefix="voice-ab-", dir="/tmp") as scratch, \
            transcribe_cpp.Model(weights, backend="vulkan") as model, model.session() as session, \
            private_tacita(Path(scratch)) as tacita:
        cohere_text(session, array("f", [0.0]) * 16000)  # Warm up before timing any readings.
        args.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-")
        path = Path(tempfile.mkdtemp(dir=args.output_dir, prefix=stamp)).resolve() / "results.json"
        report = dict(tacita_version=version, tacita_profile="English dictation, installed default models",
                      cohere_model=MODEL_NAME, cohere_runtime="transcribe-cpp 0.6.0",
                      cohere_device=model.device.description, cohere_style="clean English",
                      timing="Tacita streams during speech; time starts at Enter and ends at WAV/index availability. "
                             "Cohere time covers warm inference on the complete clip. Both exclude desktop paste.",
                      samples=[])
        checkpoint(path, report)
        print("Read each of the 10 sentences aloud, even if it sounds like a question. "
              "Both models will transcribe your voice automatically. Ctrl-C ends early.")
        try:
            quiz(tacita, session, report, path)
        except (EOFError, KeyboardInterrupt):
            print("\nStopped.")
        finally:
            print(f"Saved {len(report['samples'])}/{len(PROMPTS)} samples. Share this file:\n{path}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Voice comparison failed: {exc}")

import argparse
from pathlib import Path

from .recognition import default_model
from .service import request, serve


def main():
    parser = argparse.ArgumentParser(description="Thumbquill local dictation service")
    commands = parser.add_subparsers(dest="command", required=True)
    service = commands.add_parser("serve", help="keep the Cohere model loaded on the GPU")
    service.add_argument("--model", type=Path, default=default_model(), metavar="GGUF")
    commands.add_parser("status", help="check whether the service is ready")
    commands.add_parser("press", help="start recording from the default PipeWire source")
    commands.add_parser("release", help="finish recording and insert the transcript")
    commands.add_parser("copy", help="copy a transcript held after focus changed or paste failed")
    transcription = commands.add_parser("transcribe", help="print the transcript of a 16 kHz mono PCM WAV")
    transcription.add_argument("wav", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "serve":
            serve(args.model.expanduser())
        else:
            message = {"command": args.command}
            if args.command == "transcribe":
                message["path"] = str(args.wav.resolve())
            print(request(message))
    except KeyboardInterrupt:
        return
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"thumbquill: {exc}\n")

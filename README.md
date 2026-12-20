# Thumbquill

Thumbquill is local push-to-talk dictation for DankMaterialShell on niri. Hold a button to record from the default PipeWire microphone. Release it to transcribe on the GPU and paste into the window that had focus when recording started. Submission stays under your control.

## Run from the checkout

Install uv and use a Vulkan-capable GPU. Download the 2.35 GB Q8_0 model into `$XDG_CACHE_HOME/voice-compare/` (normally `~/.cache/voice-compare/`), then start the worker. The model weights are licensed under Apache 2.0. [Download Q8_0](https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf/resolve/c5ee570b152bafdede71a08da15a10526d889209/cohere-transcribe-2.0-Q8_0.gguf?download=true) · [Model card](https://huggingface.co/handy-computer/cohere-transcribe-2.0-gguf)

```sh
uv run --locked thumbquill serve
```

The worker loads Cohere Transcribe 2 once on Vulkan. Use `serve --model /path/to/cohere-transcribe-2.0-Q8_0.gguf` for another location. The comparison script in `tools/` can download and verify the default weights.

From a second terminal, check the worker or transcribe an existing 16 kHz, mono, 16-bit PCM WAV.

```sh
uv run --locked thumbquill status
uv run --locked thumbquill transcribe sample.wav
```

## Try live dictation

Bind `press` to button down and `release` to button up. For a keyboard trial, add these entries to a niri `binds` block. Replace `/path/to/thumbquill` with the absolute path to your checkout.

```kdl
Mod+Shift+F8 repeat=false { spawn "/path/to/thumbquill/.venv/bin/thumbquill" "press"; }
Mod+Shift+F9 repeat=false { spawn "/path/to/thumbquill/.venv/bin/thumbquill" "release"; }
```

Focus a text field, start recording, speak, then release. The worker uses `pw-record`, `niri`, `wl-copy`, and `dms clipboard send-paste`. Recognized terminals use Ctrl+Shift+V. The XWayland window with app ID `Chatgpt` uses `xprop` and `xdotool` to check the active X11 window and send Ctrl+V.

If focus changes or the paste command fails, click **Copy transcript** in the overlay or run `uv run --locked thumbquill copy`. The worker holds the pending text in memory until it is copied, another transcription replaces it, or the worker exits. Automatic paste also leaves the text on the clipboard. A missed release stops recording after five minutes and discards that take.

## Enable the DMS overlay

The Patchouli Knowledge portrait is AI-generated fan art based on Touhou Project by ZUN / Team Shanghai Alice. [Touhou fan creator guidelines](https://touhou-project.news/guidelines_en/)

The pill shows a live microphone level, then transcription and paste status. It leaves keyboard focus in the application and accepts a click when there is text to copy. To enable it on DMS 2.1.2, run these commands from the checkout.

```sh
plugin_dir="${XDG_CONFIG_HOME:-$HOME/.config}/dms/plugins"
mkdir -p "$plugin_dir"
ln -s "$PWD/plugin" "$plugin_dir/thumbquill"
dms ipc call plugin-scan scan
dms ipc call plugins enable thumbquill
dms ipc call thumbquill preview
```

Discovery runs asynchronously. If enable returns `PLUGIN_NOT_FOUND`, wait for `dms ipc call plugins status thumbquill` to report `disabled`, then run enable. The preview closes after 1.8 seconds. Reload edits with `dms ipc call plugins reload thumbquill`. The overlay reconnects automatically after a worker restart.

## Optional user service

With uv's default user tool directory, install the CLI and enable it for graphical logins. The worker starts after niri exports the display and focus sockets it uses for paste.

```sh
uv tool install --editable .
systemctl --user enable --now "$PWD/systemd/thumbquill.service"
```

## Development

- `src/thumbquill/` contains the CLI, worker, microphone capture, transcription, and desktop integration. The CLI and overlay talk to the worker over a private Unix socket in the user runtime directory.
- `plugin/` contains the DMS manifest and overlay.
- `tools/voice-compare.py` runs the original ten-prompt Tacita/Cohere microphone comparison and saves the results locally.

Run the focus and recording regression tests with `uv run --locked python -m unittest discover -s tests`.

Try the temporary binding in T3, Slack, a terminal, and the ChatGPT XWayland window before switching the mouse binding.

## License

Thumbquill's original code is distributed under the [MIT License](LICENSE). See the model and portrait credits above for their respective terms.

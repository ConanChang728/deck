# Install without a folder: what an app has to say

**Switched off since 2026-12-31** (`one_click` in `deck.json`). The owner found commands in a terminal, clearly written, the better way for now: `scripts` in `app.json`.

With this in `app.json` under `install`, the Deck gets the app by itself when there is no folder `deck-package`. With the folder it uses the folder. Without either, the app cannot be installed.

```json
"online": {
  "code":   {"git": "https://github.com/OWNER/APP.git", "commit": "40 characters"},
  "files":  [{"path": "models/x.onnx", "url": "https://...", "size": 38653420, "sha256": "64 characters"}],
  "pull":   [{"image": "nvcr.io/nvidia/l4t-jetpack@sha256:...", "tag": "nvcr.io/nvidia/l4t-jetpack:r36.4.0", "size": 5600000000}],
  "build":  [{"image": "app-llama:1.0", "dir": "llm", "sec": 1600, "file": "Dockerfile", "target": "app", "args": {"NAME": "value"}}],
  "licence": [{"name": "NVIDIA JetPack", "url": "https://..."}],
  "disk": 60, "minutes": [45, 120]
}
```

| Part | Rules |
|---|---|
| `code` | One exact commit. Its name is the check. The build files are in it |
| `files` | AI models. `path` is inside the folder of the app. Size in bytes. The address must be public, stay the same file, and allow to go on in the middle (GitHub releases and Hugging Face do) |
| `pull` | Ready images from their maker: fixed by the checksum, `tag` is the name that the build files use. `size` = bytes to load (the compressed layers for arm64) |
| `build` | In this order, `docker build` in the folder `dir`. `sec` = seconds on an Orin NX 16 GB. `file`, `target` and `args` only when needed. A build may load small things itself; they must be fixed versions |
| `licence` | What the person must accept before anything is loaded |
| `disk` | GB that must be free, with everything the build needs for a while |
| `minutes` | Shortest and longest time in all, for a fast and a slow connection. Measured, not guessed |

After that `apps/APP/setup.sh` runs in the folder of the app, then its start command, as with the folder. No password, no sign-in anywhere, no questions in between.

**Broken connection:** the Deck waits and goes on where it was. **Restart in the middle:** the page says so, and Install goes on with what is there; the choices are asked again, because passwords are never written down. **Stop:** takes away what was loaded.

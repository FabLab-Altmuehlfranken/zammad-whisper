# zammad-whisper

Searches open Zammad tickets for voice notes and adds a comment with a Whisper transcription


## Usage

1. Create a personal token in `Profile -> Token Access` with scope `ticket.agent`.
2. Use `uv run main.py --help` to see the available options.
   You can specify the Zammad URL and token either via env var (`ZAMMAD_URL`, `ZAMMAD_TOKEN`) or as CLI params.

### Example calls

```
uv run main.py --help
uv run main.py --run-once <ticket ID>
uv run main.py --serve
```

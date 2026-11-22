# Contributing

Thanks for taking a look. Issues and pull requests are welcome.

## Ground rules

- **Standard library only, Python 3.9+.** The status line starts a fresh Python
  process on every refresh, so avoid heavy imports (`argparse`, `typing`,
  `dataclasses` each add 20-40 ms). Check with
  `python3 -X importtime -I -S session-health demo`.
- **Read-only on the tools' files.** Adapters open logs with `"rb"`/`"r"` only;
  everything this project writes goes under its own data folder.
- **No vendor names in the core.** `events.py`, `state.py`, `metrics.py`,
  `pipeline.py`, `config.py` and `fmt.py` must stay tool-neutral; a test enforces it.
- **Only real adapters in the registry.** A new source needs fixtures that match
  the tool's actual log format (synthetic content, real structure). See
  [docs/writing-an-adapter.md](docs/writing-an-adapter.md).

## Development

```sh
python3 -m unittest discover -s tests -t . -v   # all tests, offline
./session-health demo                           # see the renderer on synthetic data
python3 scripts/render_statusline_svg.py        # refresh the README image
```

Keep fixtures synthetic: never commit real transcripts, paths, costs or ids.
Add a line to `CHANGELOG.md` under an "Unreleased" heading for user-visible changes.

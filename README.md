# godot-ctx

**Profile where AI coding agents burn tokens in your Godot 4 project — before you pay for it in quota.**

If you use Codex, Claude Code, Cursor, or another agent on a Godot project, most of your context budget is not going to your code. It is going to scene files.

We measured four public Godot projects (tiktoken `cl100k_base`, reproducible script in `benchmarks/`):

| Project | Tokens if an agent reads all project text files (`.tscn`/`.tres`/`.gd`/`project.godot`) | `.tscn` share | Saved by slimming everything to structure |
|---|---:|---:|---:|
| tps-demo | 1,749,314 | 97.9% | 98.1% (78.7% excluding one outlier file) |
| 3d/platformer | 94,191 | 84.0% | 91.6% |
| 2d/platformer | 56,125 | 64.2% | 74.9% |
| squash_the_creeps | 8,947 | 62.5% | 69.2% |

GDScript is only 0.9–15.2%. Reading code is cheap; reading scenes is not. The top 3 files in each project hold 62.7–94.8% of all tokens. The single worst file we found, `red_robot.tscn` in tps-demo, is 1,600,158 tokens — 99.5% sub-resources, mostly embedded animation keyframes an agent almost never needs to read in full.

"Slimming" in this benchmark is a crude baseline: scenes reduced to node tree + signals, `.tres` files reduced to script references only (the crudest part — graded per-type summaries are planned), scripts to signatures. The profiler's job is diagnosis first: show the numbers, then suggest what to ignore.

## Quickstart

Requires Python 3.10+ and one dependency (tiktoken):

```bash
pip install .
godot-ctx profile /path/to/your/godot/project
godot-ctx brief /path/to/your/godot/project --budget 4000
godot-ctx ignore /path/to/your/godot/project
```

From a clone without installing:

```bash
pip install tiktoken
PYTHONPATH=src python -m godot_ctx profile /path/to/your/godot/project
```

To try it immediately on the bundled sample project, run `godot-ctx profile tests/fixtures/mini_project`.

- `profile` — token table per file type, top-10 token-eating files, noise breakdown (TileMap data, sub-resources, transforms, uid lines), plus an MCP tool-definition overhead estimate when an MCP config is present. Add `--json` for machine-readable output (schema-versioned, includes the full per-file list).
- `brief` — compact project summary (scene tree, signals, autoloads, script signatures, graded `.tres` summaries) with before/after token counts; `--budget N` slices strictly to fit N tokens (header and footer included), keeping the main scene and autoloads first. `--keep-prop NAME` keeps extra scene properties.
- `ignore` — copy-paste ignore rules generated from the profile: plain path list, `AGENTS.md` and `CLAUDE.md` snippets, and `.cursorignore`-style rules (`--format` to pick one, `--threshold` to tune). `project.godot` and scripts are never hard-ignored.

The tokenizer vocabulary ships inside the package, so the first run works offline. The tool is read-only: it never writes into your project. Exit codes: 0 = ok (binary scenes and Godot 3 format=2 files are reported as info), 1 = malformed input with located warnings, 2 = no `project.godot` anchor.

To reproduce the benchmark numbers above:

```bash
python benchmarks/measure_tokens.py /path/to/project --json out.json
python benchmarks/measure_tokens.py /path/to/project --full --json full.json
```

Raw results are in `benchmarks/results.json` and `benchmarks/per-file.json`; method and limits in `benchmarks/token-measurement.md`.

## Status

v0.1: `profile` / `brief` / `ignore` implemented and tested (see `tests/`). Acceptance so far: profile totals, per-type counts, top-10, and the full per-file list on the four benchmark projects match the independent measurement script exactly (177 files); noise categories are mutually exclusive; brief budgets are strict. Known v0.2 candidates are listed in `SPEC.md` (shape-size summaries, value-aware section splitting, legacy int resource ids).

## Testers wanted

Building this in the open. The most useful thing you can send is your worst `.tscn` — the bloated one with embedded animations or a giant TileMap — so the measurement script and parser get tested against real edge cases, not just demos. Open an issue with the file, or run the script locally and share just the numbers if you'd rather not share the file. Tell us what agent you use, too.

Questions we're validating right now:

1. Do you hit token/quota walls using agents with Godot? How often?
2. Did you know scene files dominate the bill?
3. Would a profile + ignore rules change how you work, or do you already handle this another way?

## Method and limits

- Tokenizer: `cl100k_base` approximation. Absolute counts differ per model; the structure (which files dominate) is stable.
- "Slimming" in the benchmark is a crude baseline (node tree + signals + script signatures). The profiler's job is diagnosis first: show the numbers, then suggest what to ignore.
- Sample is official Godot demos. Real projects are likely worse where animation/mesh data is embedded — unmeasured until community data comes in.

## Disclosure

This tool is developed with AI assistance: agents write code under the maintainer's direction, and every change is reviewed and tested before it lands. The measurements are reproducible from the scripts in `benchmarks/`.

## License

MIT.

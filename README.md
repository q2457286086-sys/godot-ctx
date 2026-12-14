# godot-ctx

Profile where your Godot project burns AI tokens — and slim it down.

## Why

When you feed a Godot project to an AI assistant, where do the tokens actually go? `godot-ctx` profiles your project so you can see what is eating your context window.

Early numbers:

- `.tscn` scene files account for **62.5–97.9%** of a project's token footprint.
- Slimming them down can save **69.2–98.1%** of those tokens.

## What it does

One command produces:

- A profiling table showing where your project's AI tokens are spent
- Ignore rules to keep heavy scene data out of your AI context

## Status

`godot-ctx` is in early development.

## Talk to us

Do you use AI to write Godot? We would love to hear your pain points in a short 15-minute interview. Please open an issue or reach out — your experience will help shape the tool.

---
name: Bug report
about: Report incorrect discovery, configuration generation, installation, or recovery
title: ""
labels: bug
assignees: ""
---

## Environment

- Distribution and version:
- Python version:
- PipeWire version:
- WirePlumber version:
- Desktop environment:
- Audio hardware:

## What happened?

Describe the observed behavior.

## What did you expect?

Describe the expected endpoint or route behavior.

## Reproduction

List exact steps, including whether you previewed, installed, refreshed, or uninstalled.

## Sanitized diagnostics

Include relevant output from:

```bash
./audio-device-toggle.py --list
wpctl status
```

If needed, include relevant `wpctl inspect` or `pw-dump` excerpts. Remove serial numbers, usernames, hostnames, and unrelated application information.

## Preview files

If configuration generation is involved, include the relevant generated files from the `/tmp/audio-device-toggle-bundle-*` preview. Do not include sensitive information.

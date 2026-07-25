# Contributing

Contributions are welcome, especially fixtures and behavior reports from different PipeWire, WirePlumber, ACP, and UCM configurations.

## Development setup

No Python packages are required. Use Python 3.10 or newer:

```bash
git clone https://github.com/shimon/linux-audio-device-toggler.git
cd linux-audio-device-toggler
make check
```

## Testing changes

Use test-driven development for behavioral changes:

1. Add a focused failing test under `tests/`.
2. Confirm that it fails for the intended reason.
3. Implement the smallest safe change.
4. Run the complete suite with `make check`.

Tests must not write to `/etc`, invoke `sudo`, or restart host audio services. Privileged workflows should be tested through pure bundle-generation and path-validation functions or isolated command runners.

## Pull requests

Please include:

- The problem and affected audio hardware/configuration.
- Relevant stable properties from `pw-dump` or `wpctl inspect` with serial numbers or other personal identifiers removed.
- Tests for new parsing or generation behavior.
- Notes about ACP versus UCM behavior.
- Confirmation that `make check` passes.

## Safety expectations

Changes involving privileged file operations must:

- Use argument-vector subprocess calls; never use `shell=True`.
- Validate every destination and deletion path against a narrow allowlist.
- Keep distribution-owned files under `/usr/share` read-only.
- Preserve a preview-first workflow.
- Keep uninstall capable of recovering from malformed state.

## Style

Favor the Python standard library and straightforward data structures. Avoid adding runtime dependencies unless they materially improve safety or portability.

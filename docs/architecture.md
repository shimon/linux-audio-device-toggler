# Architecture

## Overview

`audio-device-toggle.py` is a single-file, standard-library Python application. Its workflow is deliberately split into discovery, state modeling, pure configuration generation, preview, and privileged application.

```text
pw-dump + optional udevadm
          │
          ▼
 parse PipeWire devices, nodes, and EnumRoute parameters
          │
          ▼
 stable endpoint/route state keyed by ALSA names
          │
          ├── render WirePlumber node/device rules
          ├── render ACP profile overrides
          └── render ownership manifest
                         │
                         ▼
             preview bundle under /tmp
                         │
                 explicit user choice
                         ▼
          sudo install / sudo rm + user service restart
```

## Discovery

The application reads `pw-dump` JSON and considers:

- `PipeWire:Interface:Device` objects with `media.class = Audio/Device`.
- `PipeWire:Interface:Node` objects with `media.class = Audio/Sink` or `Audio/Source`.
- `EnumRoute` parameters on ALSA devices.

Transient numeric IDs are used only to associate live objects during discovery. Persistent keys use stable `device.name`, `node.name`, and route names.

When available, `udevadm` supplies `ACP_PROFILE_SET` for cards that use a device-specific profile set.

## Endpoint and route model

An **endpoint** is a complete PipeWire sink or source. Disabling it produces a WirePlumber rule with `node.disabled = true`.

A **route** is an ALSA card port associated with an endpoint through `card.profile.device` and the route's `devices` list. Child routes are displayed when multiple chooser routes map to one endpoint.

ACP routes normally have path-like names such as:

- `analog-output-speaker`
- `analog-output-headphones`
- `analog-input-mic`

UCM routes conventionally use names such as `[Out] Speaker`. The utility identifies these as unsupported for individual ACP rewriting and directs the user to disable the corresponding endpoint.

## ACP profile generation

For each card with disabled routes:

1. Find the trusted base profile set under `/etc/alsa-card-profile/mixer/profile-sets` or `/usr/share/alsa-card-profile/mixer/profile-sets`.
2. Reject absolute paths, generated profile names, and unexpected filename syntax.
3. Parse mapping sections and remove selected exact path tokens from `paths-input` and `paths-output` declarations.
4. Generate a small profile that includes the trusted base and overrides only changed mapping fields.
5. Generate a WirePlumber device rule assigning the custom profile set and disabling UCM for that ACP-managed card.

The generated filename is `audio-device-toggle-<12 hex characters>.conf`, where the suffix is derived from the stable ALSA card name.

## Bundle contents

The in-memory bundle maps final absolute destinations to complete file contents. A preview mirrors those paths beneath a temporary directory and includes `INSTALL-PLAN.txt`.

Final destinations are limited to:

- `/etc/wireplumber/wireplumber.conf.d/51-audio-device-toggle.conf`
- `/etc/audio-device-toggle/manifest.json`
- `/etc/alsa-card-profile/mixer/profile-sets/audio-device-toggle-<hash>.conf`

The manifest stores:

- Format version
- Generator name
- Every managed file
- Stable endpoint and route state

The manifest also allows disabled or disconnected devices to remain visible for later re-enabling.

## Privilege boundary

Discovery, selection, rendering, and preview run without privilege. The script invokes `sudo` only after explicit confirmation for:

- `install -D -m 0644` to approved destinations
- `rm -f --` for approved managed paths

No subprocess uses `shell=True`. The manifest is installed last so it describes the completed target bundle.

## Recovery and compatibility

- The previous endpoint-only metadata format embedded in the WirePlumber fragment is imported.
- Invalid JSON or structurally invalid manifests do not block uninstall.
- Recovery scans only fixed destinations and generated profile names matching the exact hash format.
- Refresh preserves the original base profile so a generated ACP profile can never include itself.

## Testing strategy

The test suite concentrates on pure behavior and temporary filesystem operations:

- Device/node/route association
- Endpoint and route bundle generation
- Exact route removal from profile mappings
- Preview path mirroring
- Managed-path rejection
- Base-profile trust restrictions
- Refresh/self-inclusion regression
- Malformed-manifest uninstall recovery

Tests do not invoke `sudo`, write to `/etc`, or restart audio services.

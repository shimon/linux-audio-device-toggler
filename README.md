# Linux Audio Device Toggler

An interactive, dependency-free Python utility for hiding unwanted PipeWire/WirePlumber audio choices on Linux.

It works at both levels exposed by common desktop audio choosers:

- **Endpoints** — an entire PipeWire input or output node, such as an HDMI output or USB microphone.
- **Routes** — choices within one endpoint, such as **Speakers** and **Headphones** on the same Sound Blaster device.

The tool can preview every generated file under `/tmp`, install the bundle with `sudo`, restart WirePlumber, and uninstall its own files to restore the default configuration.

## Why this exists

GNOME and other desktops often show every audio endpoint and route reported by ALSA, even when you only use a small subset. WirePlumber's `node.disabled` property can hide whole endpoints, but entries such as “Speakers” and “Headphones” may be routes on one endpoint and require a custom ALSA Card Profile (ACP) instead.

This utility presents both layers in one interface and generates the appropriate configuration.

## Requirements

- Linux with PipeWire and WirePlumber
- Python 3.10 or newer
- `pw-dump`
- `systemctl` with a per-user `wireplumber.service`
- `sudo` for installation and uninstallation
- `udevadm` is optional but improves detection of device-specific ACP profile sets

It has no third-party Python dependencies.

The tool was developed and tested on Ubuntu with PipeWire 1.6 and WirePlumber 0.5.

## Installation

Clone the repository:

```bash
git clone https://github.com/shimon/linux-audio-device-toggler.git
cd linux-audio-device-toggler
```

Run it directly:

```bash
./audio-device-toggle.py
```

Or install the script for your user:

```bash
install -Dm755 audio-device-toggle.py ~/.local/bin/audio-device-toggle
```

Ensure `~/.local/bin` is in your `PATH`, then run:

```bash
audio-device-toggle
```

## Usage

The interactive display groups entries into outputs and inputs. Parent rows represent complete endpoints; indented rows represent routes within an endpoint.

```text
OUTPUTS
   1. [ENABLED ] Sound Blaster G3 Analog Stereo (entire endpoint)
      alsa_output.usb-....analog-stereo
       2. [ENABLED ] Headphones (route)
          analog-output-headphones
       3. [ENABLED ] Speakers (route)
          analog-output-speaker
```

Enter a number, comma-separated numbers, or a range to toggle entries:

```text
2
2,5,8
3-6
```

Commands:

```text
p = preview complete installation bundle under /tmp
i = install required files with sudo and restart WirePlumber
u = uninstall managed files and restore defaults
r = rediscover live devices
q = quit without installing
```

### Preview before installing

Choose `p`, or run:

```bash
./audio-device-toggle.py --preview
```

A preview resembles:

```text
/tmp/audio-device-toggle-bundle-XXXXXXXX/
├── INSTALL-PLAN.txt
└── etc/
    ├── alsa-card-profile/mixer/profile-sets/
    │   └── audio-device-toggle-XXXXXXXXXXXX.conf
    ├── audio-device-toggle/
    │   └── manifest.json
    └── wireplumber/wireplumber.conf.d/
        └── 51-audio-device-toggle.conf
```

The preview mirrors final absolute destinations underneath its own directory. It makes no system changes.

### Install

Choose `i` in the interactive interface. The tool:

1. Builds a fresh preview bundle under `/tmp`.
2. Installs only allowlisted generated files using `sudo install`.
3. Removes obsolete files from an earlier bundle.
4. Restarts the per-user `wireplumber.service`.
5. Confirms that WirePlumber is active.

Reopen GNOME Settings afterward. Applications that cache device lists, particularly browsers and conferencing tools, may also need restarting.

### Restore defaults

Choose `u`, or run:

```bash
./audio-device-toggle.py --uninstall
```

The utility removes its manifest, WirePlumber fragment, and generated ACP profiles, then restarts WirePlumber. It also recognizes the configuration format used by the original endpoint-only version of the script.

## Noninteractive inspection

```bash
# List current endpoint and route state
./audio-device-toggle.py --list

# Print the generated WirePlumber fragment
./audio-device-toggle.py --render

# Create a preview bundle under /tmp
./audio-device-toggle.py --preview

# Remove managed files and restore defaults
./audio-device-toggle.py --uninstall
```

## How it works

### Endpoint-level hiding

The utility writes a WirePlumber fragment containing rules such as:

```ini
monitor.alsa.rules = [
  {
    matches = [
      { node.name = "alsa_output.example" }
    ]
    actions = {
      update-props = {
        node.disabled = true
      }
    }
  }
]
```

### Route-level hiding

When one ACP endpoint exposes multiple routes, the utility creates a device-specific profile set that includes the trusted base profile and overrides affected `paths-input` or `paths-output` declarations. It then assigns that generated profile to the matching ALSA card with a WirePlumber device rule.

Generated profile names are derived from a SHA-256 digest of the stable ALSA card name, not from transient PipeWire object IDs.

### State and safety

- Numeric PipeWire IDs are never persisted because they change between sessions.
- The manifest records stable endpoint/route names and every file owned by the utility.
- Managed paths are strictly allowlisted before privileged installation or deletion.
- Subprocesses use argument vectors rather than shell command construction.
- Base ACP profiles are accepted only from package- or root-controlled profile directories.
- Corrupt manifests do not prevent recovery; uninstall falls back to recognizable owned files.

See [docs/architecture.md](docs/architecture.md) for more detail.

## Limitations

- Individual route hiding is currently supported for **ACP-backed** cards.
- ALSA UCM routes are identified but are not rewritten. For UCM devices, disable the corresponding endpoint instead. Many UCM configurations already expose one endpoint per chooser entry.
- Raw ALSA applications can bypass PipeWire and may still see hardware hidden from PipeWire-aware applications.
- Installation is system-wide, while the WirePlumber restart applies to the current user session.
- The tool intentionally does not edit distribution-owned files under `/usr/share`.

## Development

Run the tests:

```bash
python3 -m unittest discover -s tests -v
```

Run syntax checks:

```bash
python3 -m py_compile audio-device-toggle.py tests/test_audio_device_toggle.py
```

Or use:

```bash
make test
```

The tests are self-contained and do not modify the host audio configuration.

See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidance.

## Security

Installing and uninstalling configuration requires `sudo`. Preview the bundle first and review `INSTALL-PLAN.txt`. Please report security issues according to [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).

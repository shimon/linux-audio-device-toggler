#!/usr/bin/env python3
"""Interactively hide/show PipeWire ALSA endpoints and their chooser routes."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable

WIREPLUMBER_DESTINATION = Path("/etc/wireplumber/wireplumber.conf.d/51-audio-device-toggle.conf")
PROFILE_DESTINATION_DIR = Path("/etc/alsa-card-profile/mixer/profile-sets")
MANIFEST_DESTINATION = Path("/etc/audio-device-toggle/manifest.json")
SYSTEM_PROFILE_DIR = Path("/usr/share/alsa-card-profile/mixer/profile-sets")
USER_PROFILE_DIR = Path.home() / ".config/alsa-card-profile/mixer/profile-sets"
PROFILE_PREFIX = "audio-device-toggle-"
METADATA_PREFIX = "# audio-device-toggle-metadata: "
KINDS = {"Audio/Sink": "output", "Audio/Source": "input"}


def run(command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def require_commands() -> None:
    missing = [name for name in ("pw-dump", "systemctl") if shutil.which(name) is None]
    if missing:
        raise RuntimeError("Required command(s) not found: " + ", ".join(missing))


def profile_filename(device_name: str) -> str:
    digest = hashlib.sha256(device_name.encode("utf-8")).hexdigest()[:12]
    return f"{PROFILE_PREFIX}{digest}.conf"


def route_supported(route: dict[str, Any], device: dict[str, Any]) -> bool:
    # UCM route names conventionally look like "[Out] Speaker". ACP custom
    # profile sets control path-style names such as analog-output-headphones.
    name = str(route.get("name", ""))
    profile = str(device.get("base_profile", "default.conf"))
    return bool(name) and not name.startswith("[") and profile.endswith(".conf")


def parse_pipewire_objects(objects: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    devices: dict[int, dict[str, Any]] = {}
    for obj in objects:
        info = obj.get("info", {})
        props = info.get("props", {})
        if obj.get("type") != "PipeWire:Interface:Device" or props.get("media.class") != "Audio/Device":
            continue
        device_name = props.get("device.name")
        if not isinstance(device_name, str):
            continue
        devices[obj["id"]] = {
            "name": device_name,
            "description": str(props.get("device.description") or props.get("device.nick") or device_name),
            "base_profile": str(props.get("device.profile-set") or "default.conf"),
            "sysfs_path": props.get("device.sysfs.path"),
            "routes": info.get("params", {}).get("EnumRoute", []),
        }

    items: dict[str, dict[str, Any]] = {}
    for obj in objects:
        props = obj.get("info", {}).get("props", {})
        media_class = props.get("media.class")
        node_name = props.get("node.name")
        if media_class not in KINDS or not isinstance(node_name, str):
            continue
        if props.get("device.api") != "alsa" and not node_name.startswith("alsa_"):
            continue
        device_id = props.get("device.id")
        device = devices.get(int(device_id)) if isinstance(device_id, (int, str)) and str(device_id).isdigit() else None
        key = f"endpoint:{node_name}"
        endpoint = {
            "key": key,
            "level": "endpoint",
            "name": node_name,
            "description": str(props.get("node.description") or props.get("node.nick") or node_name),
            "kind": KINDS[media_class],
            "enabled": True,
            "live": True,
            "device_name": device["name"] if device else None,
            "device_description": device["description"] if device else None,
            "base_profile": device["base_profile"] if device else "default.conf",
        }
        items[key] = endpoint
        if not device:
            continue

        profile_device = props.get("card.profile.device")
        direction = "Output" if endpoint["kind"] == "output" else "Input"
        routes = [
            route for route in device["routes"]
            if route.get("direction") == direction
            and (
                profile_device is None
                or not route.get("devices")
                or int(profile_device) in route.get("devices", [])
            )
        ]
        # A one-route node is already represented accurately by the endpoint.
        # Child choices matter when GNOME offers multiple routes for one node.
        if len(routes) <= 1:
            continue
        for route in routes:
            route_name = route.get("name")
            if not isinstance(route_name, str):
                continue
            route_key = f"route:{device['name']}:{node_name}:{route_name}"
            items[route_key] = {
                "key": route_key,
                "level": "route",
                "name": route_name,
                "description": str(route.get("description") or route_name),
                "kind": endpoint["kind"],
                "enabled": True,
                "live": True,
                "parent": key,
                "device_name": device["name"],
                "device_description": device["description"],
                "base_profile": device["base_profile"],
                "supported": route_supported(route, device),
            }
    return items


def detect_udev_profile(sysfs_path: str | None) -> str | None:
    if not sysfs_path or shutil.which("udevadm") is None:
        return None
    result = run(["udevadm", "info", "--query=property", f"--path={sysfs_path}"], capture=True)
    if result.returncode:
        return None
    for line in result.stdout.splitlines():
        if line.startswith("ACP_PROFILE_SET="):
            value = line.split("=", 1)[1].strip()
            return value or None
    return None


def discover_live_items() -> dict[str, dict[str, Any]]:
    result = run(["pw-dump"], capture=True)
    if result.returncode:
        raise RuntimeError(f"pw-dump failed: {result.stderr.strip() or 'unknown error'}")
    try:
        objects = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Could not parse pw-dump output: {exc}") from exc

    # Add udev-selected profile sets to the object properties before parsing.
    for obj in objects:
        props = obj.get("info", {}).get("props", {})
        if obj.get("type") == "PipeWire:Interface:Device" and props.get("media.class") == "Audio/Device":
            profile = detect_udev_profile(props.get("device.sysfs.path"))
            if profile and not props.get("device.profile-set"):
                props["device.profile-set"] = profile
    return parse_pipewire_objects(objects)


def encode_state(items: dict[str, dict[str, Any]]) -> str:
    records = list(items.values())
    raw = json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_old_metadata(path: Path) -> dict[str, dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    for line in text.splitlines():
        if not line.startswith(METADATA_PREFIX):
            continue
        try:
            records = json.loads(base64.urlsafe_b64decode(line[len(METADATA_PREFIX):].strip()).decode("utf-8"))
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Invalid metadata in {path}: {exc}") from exc
        result: dict[str, dict[str, Any]] = {}
        for record in records:
            if record.get("level"):
                key = record.get("key")
                if isinstance(key, str):
                    result[key] = record
            elif isinstance(record.get("name"), str):
                # Backward compatibility with version 1 of this script.
                key = f"endpoint:{record['name']}"
                result[key] = {**record, "key": key, "level": "endpoint", "enabled": False, "live": False}
        return result
    return {}


def read_manifest() -> dict[str, Any] | None:
    try:
        data = json.loads(MANIFEST_DESTINATION.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read {MANIFEST_DESTINATION}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Invalid manifest at {MANIFEST_DESTINATION}: root must be an object")
    for field in ("managed_files", "items"):
        if field in data and not isinstance(data[field], list):
            raise RuntimeError(
                f"Invalid manifest at {MANIFEST_DESTINATION}: {field} must be a list"
            )
    return data


def load_items() -> dict[str, dict[str, Any]]:
    live = discover_live_items()
    manifest = read_manifest()
    stored_records = manifest.get("items", []) if manifest else []
    stored = {
        item["key"]: item for item in stored_records
        if isinstance(item, dict) and isinstance(item.get("key"), str)
    }
    if not stored:
        stored = decode_old_metadata(WIREPLUMBER_DESTINATION)

    combined: dict[str, dict[str, Any]] = {}
    for key, record in stored.items():
        combined[key] = {**record, "live": False}
    for key, record in live.items():
        if key in stored:
            combined[key] = {
                **record,
                "enabled": bool(stored[key].get("enabled", True)),
                "base_profile": stored[key].get("base_profile", record.get("base_profile", "default.conf")),
            }
        else:
            combined[key] = record
    return combined


def ordered_endpoints(items: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        (item for item in items.values() if item.get("level") == "endpoint"),
        key=lambda item: (0 if item["kind"] == "output" else 1, item["description"].casefold(), item["name"]),
    )


def display(items: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    selectable: list[dict[str, Any]] = []
    endpoints = ordered_endpoints(items)
    print("\nAudio chooser entries (PipeWire endpoints and routes)")
    print("=" * 54)
    for kind in ("output", "input"):
        print(f"\n{kind.upper()}S")
        group = [item for item in endpoints if item["kind"] == kind]
        if not group:
            print("  (none found)")
            continue
        for endpoint in group:
            selectable.append(endpoint)
            number = len(selectable)
            state = "ENABLED " if endpoint["enabled"] else "DISABLED"
            stale = " [hidden/not connected]" if not endpoint.get("live") else ""
            print(f"  {number:2}. [{state}] {endpoint['description']} (entire endpoint){stale}")
            print(f"      {endpoint['name']}")
            children = sorted(
                (item for item in items.values() if item.get("parent") == endpoint["key"]),
                key=lambda item: (item["description"].casefold(), item["name"]),
            )
            for child in children:
                child_state = "ENABLED " if child["enabled"] else "DISABLED"
                stale = " [hidden/not connected]" if not child.get("live") else ""
                if child.get("supported"):
                    selectable.append(child)
                    child_number = f"{len(selectable):2}."
                else:
                    child_number = " --"
                    stale += " [UCM route: disable its endpoint instead]"
                print(f"      {child_number} [{child_state}] {child['description']} (route){stale}")
                print(f"          {child['name']}")
    return selectable


def parse_selection(text: str, count: int) -> list[int]:
    selections: set[int] = set()
    for token in text.replace(",", " ").split():
        if "-" in token:
            start_text, end_text = token.split("-", 1)
            start, end = int(start_text), int(end_text)
            if start > end:
                start, end = end, start
            selections.update(range(start, end + 1))
        else:
            selections.add(int(token))
    if not selections or min(selections) < 1 or max(selections) > count:
        raise ValueError(f"choose numbers between 1 and {count}")
    return sorted(selections)


def find_profile_path(name: str) -> Path:
    if (
        not re.fullmatch(r"[A-Za-z0-9_.+-]+\.conf", name)
        or name.startswith(PROFILE_PREFIX)
    ):
        raise RuntimeError(f"Refusing untrusted ALSA profile-set name: {name!r}")
    # Only root/package controlled locations are eligible. Never embed an
    # absolute path supplied by PipeWire or a mutable file from the user's home.
    for directory in (PROFILE_DESTINATION_DIR, SYSTEM_PROFILE_DIR):
        path = directory / name
        if path.is_file():
            return path
    raise RuntimeError(f"Could not locate ALSA profile set {name!r}")


def parse_profile_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        match = re.match(r"^\s*\[([^]]+)\]\s*$", line)
        if match:
            current = match.group(1)
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return sections


def render_profile_override(base_path: Path, base_text: str, disabled_routes: set[str]) -> str:
    overrides: list[str] = []
    for section, lines in parse_profile_sections(base_text).items():
        changed: list[str] = []
        for line in lines:
            match = re.match(r"^(\s*paths-(?:input|output)\s*=\s*)(.*?)(\s*)$", line)
            if not match:
                continue
            paths = match.group(2).split()
            filtered = [path for path in paths if path not in disabled_routes]
            if filtered != paths:
                changed.append(match.group(1) + " ".join(filtered))
        if changed:
            overrides.extend([f"[{section}]", *changed, ""])
    if not overrides:
        raise RuntimeError(
            "Selected route(s) were not found in the base profile set "
            f"{base_path}: {', '.join(sorted(disabled_routes))}"
        )
    return "\n".join([
        "# Generated by audio-device-toggle.py; do not edit.",
        f".include {base_path}",
        "",
        *overrides,
    ]).rstrip() + "\n"


def render_wireplumber(items: dict[str, dict[str, Any]], device_profiles: dict[str, str]) -> str:
    disabled_endpoints = [
        item for item in ordered_endpoints(items) if not item.get("enabled", True)
    ]
    lines = [
        "# Generated by audio-device-toggle.py; manual changes may be overwritten.",
        METADATA_PREFIX + encode_state(items),
        "monitor.alsa.rules = [",
    ]
    if disabled_endpoints:
        lines.extend(["  {", "    matches = ["])
        for item in disabled_endpoints:
            lines.append(f"      {{ node.name = {json.dumps(item['name'], ensure_ascii=False)} }}")
        lines.extend([
            "    ]", "    actions = {", "      update-props = {",
            "        node.disabled = true", "      }", "    }", "  }",
        ])
    for device_name, filename in sorted(device_profiles.items()):
        lines.extend([
            "  {", "    matches = [",
            f"      {{ device.name = {json.dumps(device_name, ensure_ascii=False)} }}",
            "    ]", "    actions = {", "      update-props = {",
            "        api.alsa.use-ucm = false",
            f"        device.profile-set = {json.dumps(filename)}",
            "      }", "    }", "  }",
        ])
    lines.extend(["]", ""])
    return "\n".join(lines)


def build_bundle_files(
    items: dict[str, dict[str, Any]],
    profile_contents: dict[str, str] | None = None,
) -> dict[Path, str]:
    disabled_by_device: dict[str, set[str]] = {}
    base_by_device: dict[str, str] = {}
    for item in items.values():
        if item.get("level") != "route" or item.get("enabled", True):
            continue
        if not item.get("supported"):
            raise RuntimeError(f"Route {item['description']!r} cannot be disabled with an ACP profile set")
        device_name = item.get("device_name")
        if not isinstance(device_name, str):
            raise RuntimeError(f"Route {item['description']!r} has no parent ALSA card")
        disabled_by_device.setdefault(device_name, set()).add(item["name"])
        base_by_device[device_name] = str(item.get("base_profile") or "default.conf")

    files: dict[Path, str] = {}
    device_profiles: dict[str, str] = {}
    for device_name, routes in sorted(disabled_by_device.items()):
        base_name = base_by_device[device_name]
        if profile_contents is not None:
            if base_name not in profile_contents:
                raise RuntimeError(f"No supplied profile content for {base_name}")
            base_path = SYSTEM_PROFILE_DIR / base_name
            base_text = profile_contents[base_name]
        else:
            base_path = find_profile_path(base_name)
            base_text = base_path.read_text(encoding="utf-8")
        filename = profile_filename(device_name)
        destination = PROFILE_DESTINATION_DIR / filename
        files[destination] = render_profile_override(base_path, base_text, routes)
        device_profiles[device_name] = filename

    files[WIREPLUMBER_DESTINATION] = render_wireplumber(items, device_profiles)
    managed = sorted(str(path) for path in [*files.keys(), MANIFEST_DESTINATION])
    manifest = {
        "format": 2,
        "generator": "audio-device-toggle.py",
        "managed_files": managed,
        "items": list(items.values()),
    }
    files[MANIFEST_DESTINATION] = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    return files


def write_preview_bundle(files: dict[Path, str], root: Path | None = None) -> Path:
    if root is None:
        root = Path(tempfile.mkdtemp(prefix="audio-device-toggle-bundle-"))
    root.mkdir(parents=True, exist_ok=True)
    for destination, content in files.items():
        relative = destination.relative_to("/")
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        path.chmod(0o644)
    plan = root / "INSTALL-PLAN.txt"
    plan.write_text(
        "This preview mirrors final absolute destinations under this directory.\n\n"
        + "\n".join(f"{root / path.relative_to('/')} -> {path}" for path in sorted(files, key=str))
        + "\n",
        encoding="utf-8",
    )
    return root


def validate_managed_paths(paths: list[Path]) -> None:
    for path in paths:
        valid = (
            path == WIREPLUMBER_DESTINATION
            or path == MANIFEST_DESTINATION
            or (
                path.parent == PROFILE_DESTINATION_DIR
                and re.fullmatch(r"audio-device-toggle-[0-9a-f]{12}\.conf", path.name) is not None
            )
        )
        if not valid:
            raise RuntimeError(f"Refusing to manage unexpected path: {path}")


def previous_managed_paths() -> list[Path]:
    manifest = read_manifest()
    if not manifest:
        return [WIREPLUMBER_DESTINATION] if WIREPLUMBER_DESTINATION.exists() else []
    paths = [Path(value) for value in manifest.get("managed_files", []) if isinstance(value, str)]
    validate_managed_paths(paths)
    return paths


def collect_uninstall_paths() -> tuple[list[Path], str | None]:
    warning: str | None = None
    paths: set[Path] = set()
    try:
        paths.update(previous_managed_paths())
    except RuntimeError as exc:
        # A damaged or hostile manifest must not prevent recovery of the fixed,
        # recognizable files owned by this utility.
        warning = str(exc)
    if PROFILE_DESTINATION_DIR.exists():
        for candidate in PROFILE_DESTINATION_DIR.glob(f"{PROFILE_PREFIX}*.conf"):
            if re.fullmatch(r"audio-device-toggle-[0-9a-f]{12}\.conf", candidate.name):
                paths.add(candidate)
    if WIREPLUMBER_DESTINATION.exists():
        paths.add(WIREPLUMBER_DESTINATION)
    if MANIFEST_DESTINATION.exists():
        paths.add(MANIFEST_DESTINATION)
    ordered = sorted(paths, key=str)
    validate_managed_paths(ordered)
    return ordered, warning


def restart_audio_services() -> bool:
    print("Restarting WirePlumber...")
    result = run(["systemctl", "--user", "restart", "wireplumber.service"])
    if result.returncode:
        print("WirePlumber restart failed.", file=sys.stderr)
        return False
    active = run(["systemctl", "--user", "is-active", "--quiet", "wireplumber.service"])
    if active.returncode:
        print("WirePlumber is not active after restart.", file=sys.stderr)
        return False
    print("WirePlumber is active. Reopen GNOME Settings; cached applications may also need restarting.")
    return True


def install_bundle(files: dict[Path, str], *, assume_yes: bool = False) -> bool:
    validate_managed_paths(list(files))
    if not assume_yes:
        answer = input(f"Install {len(files)} managed file(s) system-wide using sudo? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Installation cancelled.")
            return False
    old_path_list, manifest_warning = collect_uninstall_paths()
    if manifest_warning:
        print(f"Warning: {manifest_warning}; recovering recognizable managed files.", file=sys.stderr)
    old_paths = set(old_path_list)
    preview = write_preview_bundle(files)
    print(f"Staged installation bundle: {preview}")
    for destination in sorted(files, key=lambda path: path == MANIFEST_DESTINATION):
        source = preview / destination.relative_to("/")
        result = run(["sudo", "install", "-D", "-m", "0644", str(source), str(destination)])
        if result.returncode:
            print(f"Installation failed while writing {destination}.", file=sys.stderr)
            return False
    obsolete = sorted(old_paths - set(files), key=str)
    validate_managed_paths(obsolete)
    if obsolete:
        result = run(["sudo", "rm", "-f", "--", *map(str, obsolete)])
        if result.returncode:
            print("New files installed, but obsolete managed files could not be removed.", file=sys.stderr)
            return False
    return restart_audio_services()


def uninstall(*, assume_yes: bool = False) -> bool:
    ordered, manifest_warning = collect_uninstall_paths()
    if manifest_warning:
        print(f"Warning: {manifest_warning}; removing only recognizable managed files.", file=sys.stderr)
    if not ordered:
        print("No files installed by audio-device-toggle.py were found.")
        return True
    if not assume_yes:
        print("The following managed files will be removed:")
        for path in ordered:
            print(f"  {path}")
        answer = input("Restore the default audio configuration using sudo? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Uninstall cancelled.")
            return False
    result = run(["sudo", "rm", "-f", "--", *map(str, ordered)])
    if result.returncode:
        print("Uninstall failed.", file=sys.stderr)
        return False
    return restart_audio_services()


def refresh_items(items: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    live = discover_live_items()
    refreshed = {key: {**item, "live": False} for key, item in items.items()}
    for key, item in live.items():
        if key in refreshed:
            previous = refreshed[key]
            refreshed[key] = {
                **item,
                "enabled": previous.get("enabled", True),
                # Live discovery after installation sees our generated profile.
                # Keep the original base to prevent a self-including override.
                "base_profile": previous.get("base_profile", item.get("base_profile", "default.conf")),
            }
        else:
            refreshed[key] = item
    return refreshed


def interactive() -> int:
    require_commands()
    items = load_items()
    if not items:
        print("No ALSA audio endpoints were found.", file=sys.stderr)
        return 1
    while True:
        selectable = display(items)
        print("\nEnter numbers (for example 2,4-6) to toggle endpoints or routes.")
        print("  p = preview complete installation bundle under /tmp")
        print("  i = install required files with sudo and restart WirePlumber")
        print("  u = uninstall managed files and restore defaults")
        print("  r = rediscover live devices   q = quit without installing")
        choice = input("\nChoice: ").strip().lower()
        if choice == "q":
            return 0
        if choice == "r":
            items = refresh_items(items)
            continue
        if choice == "p":
            root = write_preview_bundle(build_bundle_files(items))
            print(f"\nPreview bundle written to: {root}")
            print(f"Review its INSTALL-PLAN.txt and mirrored etc/ directory.")
            continue
        if choice == "i":
            if install_bundle(build_bundle_files(items)):
                return 0
            continue
        if choice == "u":
            if uninstall():
                return 0
            continue
        try:
            selections = parse_selection(choice, len(selectable))
        except (ValueError, IndexError) as exc:
            print(f"Invalid selection: {exc}", file=sys.stderr)
            continue
        for number in selections:
            item = selectable[number - 1]
            item["enabled"] = not item["enabled"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list endpoint and route state non-interactively")
    parser.add_argument("--preview", action="store_true", help="write the current selection as a bundle under /tmp")
    parser.add_argument("--render", action="store_true", help="print the generated WirePlumber configuration")
    parser.add_argument("--uninstall", action="store_true", help="remove managed files and restore defaults")
    args = parser.parse_args()
    try:
        require_commands()
        if args.uninstall:
            return 0 if uninstall() else 1
        if args.list or args.preview or args.render:
            items = load_items()
            if args.list:
                display(items)
            files = build_bundle_files(items) if args.preview or args.render else {}
            if args.preview:
                print(write_preview_bundle(files))
            if args.render:
                print(files[WIREPLUMBER_DESTINATION], end="")
            return 0
        return interactive()
    except (RuntimeError, OSError, KeyboardInterrupt, EOFError) as exc:
        if isinstance(exc, KeyboardInterrupt):
            print()
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

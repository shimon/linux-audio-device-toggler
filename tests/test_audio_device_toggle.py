#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "audio-device-toggle.py"
spec = importlib.util.spec_from_file_location("audio_device_toggle", SCRIPT)
adt = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(adt)


class DiscoveryTests(unittest.TestCase):
    def test_parse_objects_associates_multiple_routes_with_one_endpoint(self):
        objects = [
            {
                "id": 10,
                "type": "PipeWire:Interface:Device",
                "info": {
                    "props": {
                        "media.class": "Audio/Device",
                        "device.name": "alsa_card.usb-Test",
                        "device.description": "Test Card",
                        "device.api": "alsa",
                    },
                    "params": {
                        "EnumRoute": [
                            {"index": 2, "direction": "Output", "name": "analog-output-speaker", "description": "Speakers", "devices": [5]},
                            {"index": 3, "direction": "Output", "name": "analog-output-headphones", "description": "Headphones", "devices": [5]},
                        ]
                    },
                },
            },
            {
                "id": 11,
                "type": "PipeWire:Interface:Node",
                "info": {
                    "props": {
                        "media.class": "Audio/Sink",
                        "node.name": "alsa_output.usb-Test.analog-stereo",
                        "node.description": "Test Card Analog Stereo",
                        "device.api": "alsa",
                        "device.id": 10,
                        "card.profile.device": 5,
                        "device.routes": 2,
                    }
                },
            },
        ]

        items = adt.parse_pipewire_objects(objects)

        endpoint = items["endpoint:alsa_output.usb-Test.analog-stereo"]
        self.assertEqual(endpoint["level"], "endpoint")
        self.assertEqual(endpoint["kind"], "output")
        children = [item for item in items.values() if item.get("parent") == endpoint["key"]]
        self.assertEqual({item["description"] for item in children}, {"Speakers", "Headphones"})
        self.assertTrue(all(item["level"] == "route" for item in children))
        self.assertTrue(all(item["supported"] for item in children))


class ProfileGenerationTests(unittest.TestCase):
    BASE_PROFILE = """[General]\nauto-profiles = yes\n\n[Mapping analog-stereo]\ndevice-strings = front:%f\npaths-output = analog-output analog-output-speaker analog-output-headphones\npaths-input = analog-input analog-input-mic\n\n[Mapping surround]\npaths-output = analog-output-speaker\n"""

    def test_profile_override_removes_only_selected_route(self):
        rendered = adt.render_profile_override(
            Path("/usr/share/alsa-card-profile/mixer/profile-sets/default.conf"),
            self.BASE_PROFILE,
            {"analog-output-headphones"},
        )

        self.assertIn(".include /usr/share/alsa-card-profile/mixer/profile-sets/default.conf", rendered)
        self.assertIn("[Mapping analog-stereo]", rendered)
        self.assertIn("paths-output = analog-output analog-output-speaker", rendered)
        self.assertNotIn("paths-output = analog-output analog-output-speaker analog-output-headphones", rendered)
        self.assertNotIn("[Mapping surround]", rendered)

    def test_bundle_contains_wireplumber_profile_and_manifest(self):
        items = {
            "endpoint:node": {
                "key": "endpoint:node", "level": "endpoint", "name": "node", "description": "Card Stereo",
                "kind": "output", "enabled": True, "live": True, "device_name": "alsa_card.usb-Test",
            },
            "route:card:analog-output-speaker": {
                "key": "route:card:analog-output-speaker", "level": "route", "name": "analog-output-speaker",
                "description": "Speakers", "kind": "output", "enabled": True, "live": True,
                "parent": "endpoint:node", "device_name": "alsa_card.usb-Test", "device_description": "Test Card",
                "base_profile": "default.conf", "supported": True,
            },
            "route:card:analog-output-headphones": {
                "key": "route:card:analog-output-headphones", "level": "route", "name": "analog-output-headphones",
                "description": "Headphones", "kind": "output", "enabled": False, "live": True,
                "parent": "endpoint:node", "device_name": "alsa_card.usb-Test", "device_description": "Test Card",
                "base_profile": "default.conf", "supported": True,
            },
        }
        files = adt.build_bundle_files(items, {"default.conf": self.BASE_PROFILE})

        self.assertIn(adt.WIREPLUMBER_DESTINATION, files)
        profile_paths = [path for path in files if path.parent == adt.PROFILE_DESTINATION_DIR]
        self.assertEqual(len(profile_paths), 1)
        self.assertNotIn("analog-output-headphones", files[profile_paths[0]].split("paths-output =", 1)[1])
        manifest = json.loads(files[adt.MANIFEST_DESTINATION])
        self.assertEqual(set(manifest["managed_files"]), {str(adt.WIREPLUMBER_DESTINATION), str(profile_paths[0]), str(adt.MANIFEST_DESTINATION)})
        self.assertIn("device.profile-set", files[adt.WIREPLUMBER_DESTINATION])


class BundleFilesystemTests(unittest.TestCase):
    def test_preview_writes_absolute_destinations_under_bundle_root(self):
        files = {
            Path("/etc/example/a.conf"): "a\n",
            Path("/etc/example/manifest.json"): "{}\n",
        }
        with tempfile.TemporaryDirectory() as directory:
            root = adt.write_preview_bundle(files, Path(directory) / "preview")
            self.assertEqual((root / "etc/example/a.conf").read_text(), "a\n")
            self.assertEqual((root / "etc/example/manifest.json").read_text(), "{}\n")

    def test_managed_paths_rejects_paths_outside_owned_locations(self):
        with self.assertRaises(RuntimeError):
            adt.validate_managed_paths([Path("/etc/passwd")])

    def test_refresh_preserves_original_profile_instead_of_generated_profile(self):
        old = {
            "endpoint:node": {
                "key": "endpoint:node", "level": "endpoint", "name": "node",
                "description": "Card", "kind": "output", "enabled": True,
                "live": True, "base_profile": "default.conf",
            }
        }
        live = {
            "endpoint:node": {
                **old["endpoint:node"],
                "base_profile": "audio-device-toggle-deadbeef1234.conf",
            }
        }
        original = adt.discover_live_items
        self.addCleanup(setattr, adt, "discover_live_items", original)
        adt.discover_live_items = lambda: live

        refreshed = adt.refresh_items(old)

        self.assertEqual(refreshed["endpoint:node"]["base_profile"], "default.conf")

    def test_profile_lookup_rejects_absolute_user_and_generated_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            absolute = root / "absolute.conf"
            absolute.write_text("[General]\n")
            user_dir = root / "user"
            system_dir = root / "system"
            user_dir.mkdir()
            system_dir.mkdir()
            (user_dir / "user.conf").write_text("[General]\n")
            generated = "audio-device-toggle-deadbeef1234.conf"
            (system_dir / generated).write_text("[General]\n")
            old_user, old_system = adt.USER_PROFILE_DIR, adt.SYSTEM_PROFILE_DIR
            self.addCleanup(setattr, adt, "USER_PROFILE_DIR", old_user)
            self.addCleanup(setattr, adt, "SYSTEM_PROFILE_DIR", old_system)
            adt.USER_PROFILE_DIR, adt.SYSTEM_PROFILE_DIR = user_dir, system_dir

            for name in (str(absolute), "user.conf", generated, "profile with spaces.conf"):
                with self.subTest(name=name), self.assertRaises(RuntimeError):
                    adt.find_profile_path(name)

    def test_uninstall_path_collection_recovers_from_corrupt_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original_values = (
                adt.WIREPLUMBER_DESTINATION,
                adt.MANIFEST_DESTINATION,
                adt.PROFILE_DESTINATION_DIR,
            )
            self.addCleanup(setattr, adt, "WIREPLUMBER_DESTINATION", original_values[0])
            self.addCleanup(setattr, adt, "MANIFEST_DESTINATION", original_values[1])
            self.addCleanup(setattr, adt, "PROFILE_DESTINATION_DIR", original_values[2])
            adt.WIREPLUMBER_DESTINATION = root / "wireplumber.conf"
            adt.MANIFEST_DESTINATION = root / "manifest.json"
            adt.PROFILE_DESTINATION_DIR = root / "profiles"
            adt.PROFILE_DESTINATION_DIR.mkdir()
            adt.WIREPLUMBER_DESTINATION.write_text("managed")
            adt.MANIFEST_DESTINATION.write_text("{broken")
            generated = adt.PROFILE_DESTINATION_DIR / "audio-device-toggle-deadbeef1234.conf"
            unrelated = adt.PROFILE_DESTINATION_DIR / "audio-device-toggle-not-ours.conf"
            generated.write_text("managed")
            unrelated.write_text("manual")

            paths, warning = adt.collect_uninstall_paths()

            self.assertIsNotNone(warning)
            self.assertIn(adt.WIREPLUMBER_DESTINATION, paths)
            self.assertIn(adt.MANIFEST_DESTINATION, paths)
            self.assertIn(generated, paths)
            self.assertNotIn(unrelated, paths)

    def test_uninstall_recovers_from_valid_json_with_invalid_manifest_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original_values = (
                adt.WIREPLUMBER_DESTINATION,
                adt.MANIFEST_DESTINATION,
                adt.PROFILE_DESTINATION_DIR,
            )
            self.addCleanup(setattr, adt, "WIREPLUMBER_DESTINATION", original_values[0])
            self.addCleanup(setattr, adt, "MANIFEST_DESTINATION", original_values[1])
            self.addCleanup(setattr, adt, "PROFILE_DESTINATION_DIR", original_values[2])
            adt.WIREPLUMBER_DESTINATION = root / "wireplumber.conf"
            adt.MANIFEST_DESTINATION = root / "manifest.json"
            adt.PROFILE_DESTINATION_DIR = root / "profiles"
            adt.WIREPLUMBER_DESTINATION.write_text("managed")

            for invalid in (None, 7, "not-a-list"):
                with self.subTest(managed_files=invalid):
                    adt.MANIFEST_DESTINATION.write_text(json.dumps({"managed_files": invalid}))
                    paths, warning = adt.collect_uninstall_paths()
                    self.assertIsNotNone(warning)
                    self.assertIn(adt.WIREPLUMBER_DESTINATION, paths)
                    self.assertIn(adt.MANIFEST_DESTINATION, paths)


if __name__ == "__main__":
    unittest.main(verbosity=2)

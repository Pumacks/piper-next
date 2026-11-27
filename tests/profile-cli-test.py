#!/usr/bin/env python3

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from piper.profile_cli import (  # noqa: E402
    DesktopProfileMissingError,
    ProfileCliError,
    _parser,
    activate_desktop_profile,
    activate_profile,
    list_profiles,
    select_device,
    switch_desktop_with_retry,
    switch_with_retry,
)


class FakeProfile:
    def __init__(self, index, name=None, active=False):
        self.index = index
        self.name = name
        self.is_active = active
        self.dirty = False
        self.disabled = False
        self.capabilities = []
        self.report_rate = 0
        self.report_rates = []
        self.angle_snapping = -1
        self.debounce = 0
        self.debounces = []
        self.resolutions = []
        self.buttons = []
        self.leds = []
        self.activation_count = 0

    def set_active(self):
        self.is_active = True
        self.activation_count += 1


class FakeDevice:
    def __init__(self, name="Test Mouse", model="test:model"):
        self.name = name
        self.model = model
        self.id = "device-id"
        self.profiles = [FakeProfile(0, active=True), FakeProfile(1)]
        self.active_profile = self.profiles[0]
        self.commit_count = 0

    def commit(self):
        self.commit_count += 1


class FakeNames:
    def __init__(self, aliases=None):
        self.aliases = aliases or {}

    def get(self, _device, profile):
        return self.aliases.get(profile.index)

    def set(self, _device, profile, name):
        self.aliases[profile.index] = name


class FakeVirtualProfiles:
    def __init__(self, profiles=None):
        self.profiles = profiles or []

    def list_for_model(self, _model):
        return self.profiles


def virtual_profile(name):
    return {
        "name": name,
        "settings": {
            "report_rate": 0,
            "angle_snapping": -1,
            "debounce": 0,
            "resolutions": [],
            "buttons": [],
            "leds": [],
        },
    }


class ProfileCliTest(unittest.TestCase):
    def test_selects_onboard_profile_by_local_name(self):
        device = FakeDevice()
        names = FakeNames({1: "Gaming"})

        message = activate_profile(
            device, "Gaming", names, FakeVirtualProfiles()
        )

        self.assertEqual(device.profiles[1].activation_count, 1)
        self.assertEqual(device.commit_count, 1)
        self.assertEqual(message, "Activated onboard profile 'Gaming'")

    def test_loads_virtual_profile_into_active_slot(self):
        device = FakeDevice()
        names = FakeNames()

        message = activate_profile(
            device,
            "My Game",
            names,
            FakeVirtualProfiles([virtual_profile("My Game")]),
            virtual_only=True,
        )

        self.assertEqual(names.aliases[0], "My Game")
        self.assertEqual(device.commit_count, 1)
        self.assertEqual(message, "Loaded virtual profile 'My Game' into slot 1")

    def test_native_virtual_profile_wins_over_migrated_copy(self):
        device = FakeDevice()
        names = FakeNames()
        native = virtual_profile("DayZ")
        migrated = virtual_profile("DayZ")
        migrated["migrated_from_id"] = "old-id"
        migrated["settings"] = None  # would fail to apply if chosen

        message = activate_profile(
            device,
            "DayZ",
            names,
            FakeVirtualProfiles([migrated, native]),
            virtual_only=True,
        )

        self.assertEqual(message, "Loaded virtual profile 'DayZ' into slot 1")

    def test_onboard_profile_wins_name_collision_by_default(self):
        device = FakeDevice()
        names = FakeNames({1: "Gaming"})
        virtual = FakeVirtualProfiles([virtual_profile("Gaming")])

        message = activate_profile(device, "Gaming", names, virtual)

        self.assertEqual(device.profiles[1].activation_count, 1)
        self.assertEqual(device.commit_count, 1)
        self.assertEqual(message, "Activated onboard profile 'Gaming'")

    def test_commits_active_profile_left_dirty_by_previous_switch(self):
        device = FakeDevice()
        device.profiles[0].dirty = True

        activate_profile(device, "1", FakeNames(), FakeVirtualProfiles())

        self.assertEqual(device.commit_count, 1)

    def test_multiple_devices_require_selector(self):
        devices = [FakeDevice("First"), FakeDevice("Second")]

        with self.assertRaisesRegex(ProfileCliError, "More than one mouse"):
            select_device(devices)
        self.assertIs(select_device(devices, "Second"), devices[1])

    def test_list_marks_active_profile_and_virtual_names(self):
        output = list_profiles(
            FakeDevice(),
            FakeNames({0: "Desktop"}),
            FakeVirtualProfiles([virtual_profile("My Game")]),
        )

        self.assertIn("* 1: Desktop", output)
        self.assertIn("My Game", output)

    def test_parser_accepts_restore_and_wait(self):
        args = _parser().parse_args(
            ["--profile", "DayZ", "--virtual", "--restore", "Desktop", "--wait", "9", "--", "game"]
        )

        self.assertEqual(args.restore, "Desktop")
        self.assertEqual(args.wait, 9.0)
        self.assertEqual(args.command, ["--", "game"])

    def test_switch_retries_until_the_mouse_shows_up(self):
        device = FakeDevice()
        attempts = []

        def open_device():
            attempts.append(1)
            if len(attempts) < 3:
                raise ProfileCliError("No supported mouse was found")
            return device

        clock = [0.0]
        sleeps = []

        def sleep(seconds):
            sleeps.append(seconds)
            clock[0] += seconds

        args = _parser().parse_args(["--profile", "2"])
        with tempfile.TemporaryDirectory() as directory:
            message = switch_with_retry(
                "2",
                args,
                ratbagd_api_version=2,
                config_dir=Path(directory),
                deadline=30.0,
                monotonic=lambda: clock[0],
                sleep=sleep,
                open_device=open_device,
            )

        self.assertEqual(len(attempts), 3)
        self.assertEqual(len(sleeps), 2)
        self.assertIn("Activated onboard profile", message)
        self.assertTrue(device.profiles[1].is_active)

    def test_switch_gives_up_when_the_game_already_exited(self):
        def open_device():
            raise ProfileCliError("No supported mouse was found")

        args = _parser().parse_args(["--profile", "2"])
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ProfileCliError):
                switch_with_retry(
                    "2",
                    args,
                    ratbagd_api_version=2,
                    config_dir=Path(directory),
                    deadline=1000.0,
                    should_stop=lambda: True,
                    monotonic=lambda: 0.0,
                    sleep=lambda _seconds: None,
                    open_device=open_device,
                )

    def test_parser_keeps_steam_command_after_separator(self):
        args = _parser().parse_args(
            ["--profile", "Gaming", "--", "/path/to/game", "--fullscreen"]
        )

        self.assertEqual(args.command, ["--", "/path/to/game", "--fullscreen"])

    def test_desktop_prefers_virtual_profile_over_onboard_alias(self):
        device = FakeDevice()
        device.profiles[0].is_active = False
        device.profiles[1].is_active = True
        device.active_profile = device.profiles[1]
        # Slot 1 still carries the alias of an earlier Desktop load.
        names = FakeNames({0: "Desktop"})

        message = activate_desktop_profile(
            device, names, FakeVirtualProfiles([virtual_profile("Desktop")])
        )

        self.assertEqual(message, "Loaded virtual profile 'Desktop' into slot 2")

    def test_desktop_falls_back_to_onboard_default(self):
        device = FakeDevice()
        names = FakeNames({1: "Default"})

        message = activate_desktop_profile(device, names, FakeVirtualProfiles())

        self.assertEqual(message, "Activated onboard profile 'Default'")
        self.assertTrue(device.profiles[1].is_active)

    def test_desktop_missing_is_reported(self):
        with self.assertRaises(DesktopProfileMissingError):
            activate_desktop_profile(FakeDevice(), FakeNames(), FakeVirtualProfiles())

    def test_desktop_switches_every_mouse_that_has_one(self):
        with_desktop = FakeDevice(name="G502 X", model="x")
        with_desktop.id = "a"
        without = FakeDevice(name="G502", model="y")
        without.id = "b"
        stores = {"x": [virtual_profile("Desktop")], "y": []}

        class PerModel:
            def list_for_model(self, model):
                return stores[model]

        class PerDeviceNames:
            def __init__(self):
                self.aliases = {}

            def get(self, device, profile):
                return self.aliases.get((device.id, profile.index))

            def set(self, device, profile, name):
                self.aliases[(device.id, profile.index)] = name

        args = _parser().parse_args(["--desktop"])
        messages = switch_desktop_with_retry(
            args,
            ratbagd_api_version=2,
            config_dir=Path("/nonexistent"),
            deadline=10.0,
            monotonic=lambda: 0.0,
            sleep=lambda _seconds: None,
            open_devices=lambda: [with_desktop, without],
            make_stores=lambda: (PerDeviceNames(), PerModel()),
        )

        self.assertEqual(
            messages,
            [
                "Loaded virtual profile 'Desktop' into slot 1",
                "G502 has no profile called 'Desktop' or 'Default'",
            ],
        )
        self.assertEqual(with_desktop.commit_count, 1)
        self.assertEqual(without.commit_count, 0)

    def test_desktop_waits_for_the_mouse_at_login(self):
        device = FakeDevice()
        attempts = []

        def open_devices():
            attempts.append(1)
            return [] if len(attempts) < 3 else [device]

        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        args = _parser().parse_args(["--desktop"])
        messages = switch_desktop_with_retry(
            args,
            ratbagd_api_version=2,
            config_dir=Path("/nonexistent"),
            deadline=30.0,
            monotonic=lambda: clock[0],
            sleep=sleep,
            open_devices=open_devices,
            make_stores=lambda: (FakeNames({1: "Desktop"}), FakeVirtualProfiles()),
        )

        self.assertEqual(len(attempts), 3)
        self.assertEqual(messages, ["Activated onboard profile 'Desktop'"])


if __name__ == "__main__":
    unittest.main()

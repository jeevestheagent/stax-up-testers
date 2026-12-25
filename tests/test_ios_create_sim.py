"""scripts/ios/create_sim.py: runtime version parsing and device-type fallbacks."""
import importlib.util
import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def load_create_sim():
    spec = importlib.util.spec_from_file_location(
        "ios_create_sim", ROOT / "scripts" / "ios" / "create_sim.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _runtime(version, identifier=None, available=True, supported=None):
    rt = {
        "version": version,
        "identifier": identifier or f"com.apple.CoreSimulator.SimRuntime.iOS-{version}",
        "isAvailable": available,
    }
    if supported is not None:
        rt["supportedDeviceTypes"] = supported
    return rt


def _device(name, identifier=None):
    slug = name.replace(" ", "-")
    return {
        "name": name,
        "identifier": identifier or f"com.apple.CoreSimulator.SimDeviceType.{slug}",
    }


class TestSelectSimulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_create_sim()

    def test_beta_runtime_alongside_release_runtime(self):
        data = {
            "runtimes": [
                _runtime("18.0-beta1"),
                _runtime("18.2"),
            ],
            "devicetypes": [
                _device("iPhone 15"),
                _device("iPhone 16"),
            ],
        }
        model, device_type, rt = self.mod.select_simulator(data, "iPhone 16", "18")
        self.assertEqual(model, "iPhone 16")
        self.assertEqual(device_type["name"], "iPhone 16")
        self.assertEqual(rt["version"], "18.2")

    def test_space_separated_beta_runtime_version(self):
        data = {
            "runtimes": [
                _runtime("18.2 beta"),
            ],
            "devicetypes": [
                _device("iPhone 16"),
            ],
        }
        model, device_type, rt = self.mod.select_simulator(data, "iPhone 16", "18")
        self.assertEqual(model, "iPhone 16")
        self.assertEqual(rt["version"], "18.2 beta")

    def test_missing_device_family_falls_back_to_any_available_device(self):
        data = {
            "runtimes": [
                _runtime("18.2"),
            ],
            "devicetypes": [
                _device("iPhone 16"),
            ],
        }
        model, device_type, rt = self.mod.select_simulator(data, "iPad Pro", "18")
        self.assertEqual(model, "iPhone 16")
        self.assertEqual(device_type["identifier"], "com.apple.CoreSimulator.SimDeviceType.iPhone-16")
        self.assertEqual(rt["version"], "18.2")

    def test_same_family_fallback_preferred_over_other_family(self):
        data = {
            "runtimes": [
                _runtime("18.2"),
            ],
            "devicetypes": [
                _device("iPhone 15"),
                _device("iPhone 16"),
                _device("iPad Air"),
            ],
        }
        model, _, _ = self.mod.select_simulator(data, "iPhone 17", "18")
        self.assertEqual(model, "iPhone 16")

    def test_fallback_skips_foldables_and_keeps_the_size(self):
        # Seen on a GitHub runner: the wanted models were missing and the old fallback took the last
        # iPhone in the list, a dual-screen "iPhone Duo" on which screenshots fail.
        types = [_device("iPhone 17"), _device("iPhone 17 Pro"), _device("iPhone 17 Pro Max"),
                 _device("iPhone 17e"), _device("iPhone Air"), _device("iPhone Duo")]
        data = {"runtimes": [_runtime("27.2")], "devicetypes": types}
        pick = lambda wanted: self.mod.select_simulator(data, wanted, "27")[0]
        self.assertEqual(pick("iPhone 16 Pro Max"), "iPhone 17 Pro Max")
        self.assertEqual(pick("iPhone 16e"), "iPhone 17e")
        self.assertEqual(pick("iPhone SE (3rd generation)"), "iPhone 17e")
        self.assertEqual(pick("iPhone 16"), "iPhone 17")

    def test_foldable_only_as_last_resort(self):
        data = {"runtimes": [_runtime("27.2")], "devicetypes": [_device("iPhone Duo")]}
        self.assertEqual(self.mod.select_simulator(data, "iPhone 16", "27")[0], "iPhone Duo")

    def test_main_waits_for_device_types_to_load(self):
        partial = json.dumps({"runtimes": [_runtime("27.2")], "devicetypes": [_device("iPhone Duo")]})
        full = json.dumps({"runtimes": [_runtime("27.2")], "devicetypes": [_device("iPhone Duo"), _device("iPhone 16")]})
        lists = [partial, partial, full]
        sleeps = []

        def fake_simctl(*args):
            if args[0] == "list":
                return lists.pop(0)
            return "UDID-1\n"

        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(self.mod, "simctl", side_effect=fake_simctl):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.mod.main(["iPhone 16", "27"], sleep=sleeps.append)
        self.assertEqual(len(sleeps), 2)
        self.assertIn("DEVICE=iPhone 16, iOS 27.2", stdout.getvalue())
        self.assertEqual(stderr.getvalue(), "")

    def test_main_creates_wanted_model_when_runtime_list_is_short(self):
        # Seen on Dec 21: the runtime listed only "iPhone Duo", but the Mac knew the iPhone SE.
        payload = json.dumps({
            "runtimes": [_runtime("27.2", supported=[_device("iPhone Duo")])],
            "devicetypes": [_device("iPhone Duo"), _device("iPhone SE (3rd generation)")],
        })
        created = []

        def fake_simctl(*args):
            if args[0] == "list":
                return payload
            created.append(args[2])
            return "UDID-SE\n"

        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(self.mod, "simctl", side_effect=fake_simctl):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.mod.main(["iPhone SE (3rd generation)", "27"], sleep=lambda _s: None)
        self.assertEqual(created, ["com.apple.CoreSimulator.SimDeviceType.iPhone-SE-(3rd-generation)"])
        self.assertIn("DEVICE=iPhone SE (3rd generation), iOS 27.2", stdout.getvalue())

    def test_main_substitutes_when_creating_wanted_model_fails(self):
        payload = json.dumps({
            "runtimes": [_runtime("27.2", supported=[_device("iPhone Duo"), _device("iPhone 16e")])],
            "devicetypes": [_device("iPhone Duo"), _device("iPhone 16e"), _device("iPhone 16")],
        })

        def fake_simctl(*args):
            if args[0] == "list":
                return payload
            if args[2].endswith("iPhone-16"):
                raise subprocess.CalledProcessError(1, "simctl", stderr="Incompatible device")
            return "UDID-E\n"

        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(self.mod, "simctl", side_effect=fake_simctl):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.mod.main(["iPhone 16", "27"], sleep=lambda _s: None)
        self.assertIn("DEVICE=iPhone 16e, iOS 27.2", stdout.getvalue())
        self.assertIn("Incompatible device", stderr.getvalue())

    def test_main_stops_instead_of_using_a_duo(self):
        # Seen on Dec 25: simctl refused the wanted model ("Incompatible device") and only the Duo was left.
        payload = json.dumps({
            "runtimes": [_runtime("27.2", supported=[_device("iPhone Duo")])],
            "devicetypes": [_device("iPhone Duo"), _device("iPhone 16 Pro Max")],
        })
        created = []

        def fake_simctl(*args):
            if args[0] == "list":
                return payload
            created.append(args[2])
            raise subprocess.CalledProcessError(1, "simctl", stderr="Incompatible device")

        with mock.patch.object(self.mod, "simctl", side_effect=fake_simctl):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    self.mod.main(["iPhone 16 Pro Max", "27"], sleep=lambda _s: None)
        self.assertIn("Re-run the failed job", str(ctx.exception))
        self.assertFalse(any("Duo" in c for c in created))

    def test_main_uses_another_runtime_that_supports_the_model(self):
        payload = json.dumps({
            "runtimes": [
                _runtime("26.4", supported=[_device("iPhone 16")]),
                _runtime("27.2", supported=[_device("iPhone Duo")]),
            ],
            "devicetypes": [_device("iPhone Duo"), _device("iPhone 16")],
        })
        created = []

        def fake_simctl(*args):
            if args[0] == "list":
                return payload
            if args[3].endswith("27.2"):
                raise subprocess.CalledProcessError(1, "simctl", stderr="Incompatible device")
            created.append(args[3])
            return "UDID-26\n"

        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(self.mod, "simctl", side_effect=fake_simctl):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.mod.main(["iPhone 16", "27"], sleep=lambda _s: None)
        self.assertEqual(created, ["com.apple.CoreSimulator.SimRuntime.iOS-26.4"])
        self.assertIn("DEVICE=iPhone 16, iOS 26.4", stdout.getvalue())

    def test_empty_devicetypes_raises_system_exit(self):
        data = {
            "runtimes": [
                _runtime("18.2", supported=[]),
            ],
            "devicetypes": [],
        }
        with self.assertRaises(SystemExit) as ctx:
            self.mod.select_simulator(data, "iPhone 16", "18")
        self.assertTrue(str(ctx.exception))

    def test_no_available_ios_runtime_raises_system_exit(self):
        data = {
            "runtimes": [
                _runtime("18.2", available=False),
                _runtime("11.0", identifier="com.apple.CoreSimulator.SimRuntime.watchOS-11-0"),
            ],
            "devicetypes": [_device("iPhone 16")],
        }
        with self.assertRaises(SystemExit):
            self.mod.select_simulator(data, "iPhone 16", "18")

    def test_main_outputs_udid_device_and_fallback_notice(self):
        payload = json.dumps(
            {
                "runtimes": [_runtime("18.0-beta1"), _runtime("18.2")],
                "devicetypes": [_device("iPhone 16")],
            }
        )

        def fake_simctl(*args):
            if args[0] == "list":
                return payload
            if args[0] == "create":
                return "12345678-1234-1234-1234-1234567890AB\n"
            raise AssertionError(f"unexpected simctl args: {args}")

        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(self.mod, "simctl", side_effect=fake_simctl):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                self.mod.main(["iPad Pro", "18"], sleep=lambda _s: None)

        self.assertEqual(
            stdout.getvalue().splitlines(),
            [
                "UDID=12345678-1234-1234-1234-1234567890AB",
                "DEVICE=iPhone 16, iOS 18.2",
            ],
        )
        self.assertIn(
            "iPad Pro not available for iOS 18.2: using iPhone 16",
            stderr.getvalue(),
        )


if __name__ == "__main__":
    unittest.main()

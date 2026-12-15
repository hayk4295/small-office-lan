import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest

from lan_plan import analyze


ROOT = Path(__file__).resolve().parent


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = tomllib.loads((ROOT / "office.toml").read_text(encoding="utf-8"))

    def errors(self):
        report = analyze(self.plan)
        self.assertFalse(report["valid"])
        return "\n".join(report["errors"])

    def test_sample_capacity_and_inventory(self):
        report = analyze(self.plan)
        self.assertTrue(report["valid"])
        self.assertEqual([v["dynamic_capacity"] for v in report["vlans"]], [29, 21, 0])
        self.assertEqual(len(report["inventory"]), 2)

    def test_overlapping_subnets(self):
        self.plan["vlans"][1].update(cidr="192.168.40.32/27", gateway="192.168.40.33",
                                      dhcp_start="192.168.40.40", dhcp_end="192.168.40.60")
        self.assertIn("overlaps VLAN 10", self.errors())

    def test_duplicate_vlan(self):
        self.plan["vlans"][1]["id"] = 10
        self.assertIn("Duplicate VLAN ID 10", self.errors())

    def test_gateway_and_reversed_pool(self):
        self.plan["vlans"][0]["dhcp_start"] = "192.168.40.1"
        self.plan["vlans"][1]["dhcp_end"] = "192.168.40.66"
        errors = self.errors()
        self.assertIn("DHCP pool includes the gateway", errors)
        self.assertIn("DHCP endpoints must be ordered", errors)

    def test_static_in_pool_and_reservation_outside_pool(self):
        self.plan["hosts"][0]["ip"] = "192.168.40.19"
        self.plan["hosts"][1].update(vlan=10, ip="192.168.40.44")
        errors = self.errors()
        self.assertIn("outside the DHCP pool", errors)
        self.assertIn("in the DHCP pool", errors)

    def test_broadcast_and_gateway_cannot_be_assigned(self):
        self.plan["hosts"][0].update(mode="static", ip="192.168.40.63")
        self.plan["hosts"][1]["ip"] = "192.168.40.97"
        errors = self.errors()
        self.assertIn("not a usable address", errors)
        self.assertIn("already the VLAN 30 gateway", errors)

    def test_duplicate_addresses_and_normalized_names(self):
        self.plan["hosts"].extend([
            {"name": "Second box", "vlan": 30, "mode": "static", "ip": "192.168.40.99"},
            {"name": " FILE SERVER ", "vlan": 30, "mode": "static", "ip": "192.168.40.100"},
        ])
        errors = self.errors()
        self.assertIn("already assigned", errors)
        self.assertIn("Duplicate host name", errors)

    def test_mac_is_normalized_before_deduplication(self):
        self.plan["hosts"][1]["mac"] = "02-00-00-00-00-21"
        self.assertIn("duplicate MAC address", self.errors())

    def test_unknown_field_is_not_silently_ignored(self):
        self.plan["vlans"][2]["dhp_start"] = "192.168.40.100"
        self.assertIn("Unknown VLAN field", self.errors())


class CliTests(unittest.TestCase):
    def test_cli_exit_status_and_json(self):
        command = [sys.executable, str(ROOT / "lan_plan.py")]
        good = subprocess.run(command + [str(ROOT / "office.toml"), "--format", "json"],
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertTrue(json.loads(good.stdout)["valid"])
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "office.toml"
            path.write_text((ROOT / "office.toml").read_text().replace(
                'ip = "192.168.40.99"', 'ip = "192.168.40.97"'), encoding="utf-8")
            conflict = subprocess.run(command + [str(path)], capture_output=True, text=True,
                                      timeout=10)
            self.assertEqual(conflict.returncode, 1)
            self.assertIn("already the VLAN 30 gateway", conflict.stdout)
            invalid = subprocess.run(command + [str(path.with_suffix(".missing"))],
                                     capture_output=True, text=True, timeout=10)
            self.assertEqual(invalid.returncode, 2)
            self.assertIn("Cannot read plan", invalid.stderr)

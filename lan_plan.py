"""Validate a small-office, IPv4-only LAN plan without touching the network."""

import argparse
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import sys
import tomllib


def analyze(data):
    check_fields(data, {"vlans", "hosts"}, "plan")
    errors = []
    inventory = []
    active = []
    seen_ids, seen_names, seen_macs = set(), set(), set()
    hosts = data.get("hosts", [])
    vlans = data.get("vlans")
    if not isinstance(vlans, list) or not vlans:
        raise ValueError("At least one [[vlans]] table is required.")
    if not isinstance(hosts, list):
        raise ValueError("hosts must be an array of tables.")

    for row in vlans:
        try:
            if not isinstance(row, dict):
                raise ValueError("Each VLAN must be a table.")
            check_fields(row, {"id", "name", "cidr", "gateway", "dhcp_start", "dhcp_end"}, "VLAN")
            vid = row["id"]
            if type(vid) is not int or not 1 <= vid <= 4094:
                raise ValueError("VLAN ID must be an integer from 1 to 4094.")
            if vid in seen_ids:
                raise ValueError(f"Duplicate VLAN ID {vid}.")
            seen_ids.add(vid)
            name = nonempty(row["name"], "VLAN name")
            net = IPv4Network(nonempty(row["cidr"], "CIDR"), strict=True)
            if net.prefixlen > 30:
                raise ValueError(f"VLAN {vid}: /31 and /32 are not client LANs.")
            gateway = address(row["gateway"])
            if not is_usable(gateway, net):
                raise ValueError(f"VLAN {vid}: gateway {gateway} is not usable in {net}.")
            start, end = None, None
            if "dhcp_start" in row or "dhcp_end" in row:
                start, end = address(row["dhcp_start"]), address(row["dhcp_end"])
                if not all(is_usable(ip, net) for ip in (start, end)) or start > end:
                    raise ValueError(f"VLAN {vid}: DHCP endpoints must be ordered and usable in {net}.")
                if start <= gateway <= end:
                    raise ValueError(f"VLAN {vid}: DHCP pool includes the gateway {gateway}.")
            for other in active:
                if net.overlaps(other["net"]):
                    errors.append(f"VLAN {vid} ({net}) overlaps VLAN {other['id']} ({other['net']}).")
            active.append(dict(id=vid, name=name, net=net, gateway=gateway, start=start,
                               end=end, used=set(), reservations=0))
        except KeyError as exc:
            errors.append(f"VLAN entry missing {exc.args[0]}.")
        except ValueError as exc:
            errors.append(str(exc))

    by_vlan = {row["id"]: row for row in active}
    for row in hosts:
        try:
            if not isinstance(row, dict):
                raise ValueError("Each host must be a table.")
            check_fields(row, {"name", "vlan", "ip", "mode", "mac"}, "host")
            name = nonempty(row["name"], "host name")
            key = name.casefold()
            if key in seen_names:
                raise ValueError(f"Duplicate host name {name}.")
            seen_names.add(key)
            vid = row["vlan"]
            if type(vid) is not int or vid not in by_vlan:
                raise ValueError(f"{name}: unknown or invalid VLAN {vid!r}.")
            vlan = by_vlan[vid]
            mode = row["mode"]
            if mode not in ("static", "reservation"):
                raise ValueError(f"{name}: mode must be static or reservation.")
            ip = address(row["ip"])
            if not is_usable(ip, vlan["net"]):
                raise ValueError(f"{name}: {ip} is not a usable address on VLAN {vid}.")
            if ip == vlan["gateway"]:
                raise ValueError(f"{name}: {ip} is already the VLAN {vid} gateway.")
            if ip in vlan["used"]:
                raise ValueError(f"{name}: {ip} is already assigned on VLAN {vid}.")
            in_pool = vlan["start"] is not None and vlan["start"] <= ip <= vlan["end"]
            if mode == "static" and in_pool:
                raise ValueError(f"{name}: static address {ip} is in the DHCP pool.")
            if mode == "reservation" and not in_pool:
                raise ValueError(f"{name}: reservation {ip} is outside the DHCP pool.")
            mac = None
            if "mac" in row or mode == "reservation":
                supplied = row.get("mac")
                if not isinstance(supplied, str) or not re.fullmatch(
                    r"[0-9a-fA-F]{2}([:-])(?:[0-9a-fA-F]{2}\1){4}[0-9a-fA-F]{2}", supplied
                ):
                    raise ValueError(f"{name}: supply a six-octet MAC with consistent separators.")
                mac = supplied.lower().replace("-", ":")
                if mac in seen_macs:
                    raise ValueError(f"{name}: duplicate MAC address {mac}.")
            if mac is not None:
                seen_macs.add(mac)
            vlan["used"].add(ip)
            vlan["reservations"] += mode == "reservation"
            inventory.append(dict(name=name, vlan=vid, ip=str(ip), mode=mode, mac=mac))
        except KeyError as exc:
            errors.append(f"Host entry missing {exc.args[0]}.")
        except ValueError as exc:
            errors.append(str(exc))

    summary = []
    for vlan in sorted(active, key=lambda row: row["id"]):
        start, end, net = vlan["start"], vlan["end"], vlan["net"]
        pool_size = int(end) - int(start) + 1 if start is not None else 0
        summary.append(dict(id=vlan["id"], name=vlan["name"], cidr=str(net),
                            gateway=str(vlan["gateway"]), usable_hosts=net.num_addresses - 2,
                            dhcp_pool=[str(start), str(end)] if start is not None else None,
                            reservations=vlan["reservations"],
                            dynamic_capacity=pool_size - vlan["reservations"]))
    return dict(valid=not errors, errors=errors, vlans=summary, inventory=inventory)


def check_fields(row, allowed, context):
    unknown = sorted(row.keys() - allowed)
    if unknown:
        raise ValueError(f"Unknown {context} field(s): {', '.join(unknown)}.")


def nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value.strip()


def address(value):
    return IPv4Address(nonempty(value, "IP address"))


def is_usable(ip, net):
    return ip in net and ip not in (net.network_address, net.broadcast_address)


def as_text(report):
    lines = ["LAN plan is valid." if report["valid"] else "LAN plan has conflicts."]
    for row in report["vlans"]:
        pool = "–".join(row["dhcp_pool"]) if row["dhcp_pool"] else "none"
        lines.append(f"VLAN {row['id']} {row['name']}: {row['cidr']}, gateway {row['gateway']}; "
                     f"DHCP {pool}, dynamic capacity {row['dynamic_capacity']}.")
    for row in report["inventory"]:
        lines.append(f"  {row['name']}: VLAN {row['vlan']}, {row['ip']} ({row['mode']})")
    lines.extend(f"ERROR: {error}" for error in report["errors"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="TOML network plan")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    try:
        with args.plan.open("rb") as source:
            report = analyze(tomllib.load(source))
    except (OSError, ValueError) as exc:
        print(f"Cannot read plan: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.format == "json" else as_text(report))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    sys.exit(main())

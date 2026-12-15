# Small-office LAN planner

Check a proposed IPv4 address plan before configuring a DHCP server or switch.
The example separates staff, guest Wi-Fi and infrastructure. Two offices can
argue over the same address on paper instead of discovering a conflict during
installation.

## Run it

Python 3.11 or newer; no packages to install.

```sh
python lan_plan.py office.toml
python lan_plan.py office.toml --format json > lan-report.json
python -m unittest -v
```

The staff pool runs from `192.168.40.20` to `192.168.40.49` inclusive.
There are 30 pool addresses, but the label printer reserves one, leaving
**29** for unreserved leases. This is planned capacity, not live availability.

## Use your own plan

Copy `office.toml`. A `[[vlans]]` entry needs an ID, name, CIDR and gateway.
Add both DHCP endpoints or neither. A `[[hosts]]` entry needs a unique name,
VLAN ID, IPv4 address and mode:

- A `static` address must be outside the DHCP pool.
- A `reservation` belongs inside the pool and requires a unique MAC.

The checker rejects overlapping VLAN subnets, repeated IDs and host/IP/MAC
conflicts. Network, broadcast and gateway addresses cannot be assigned to
hosts. Exit codes: **0** for valid, **1** for conflicts in the plan, **2** for
an unreadable or malformed input. When invalid, the report is diagnostic and
may omit invalid entries. Do not use that inventory to provision devices.

No network traffic is generated. The tool does not discover connected devices,
enforce VLAN isolation or generate production switch/DHCP configuration. Avoid
sharing reports made with internal addresses or hardware identifiers.

## Try it yourself

Copy the sample to `lab.toml` and change the file server's address to
`192.168.40.97`. Confirm that the gateway collision yields exit code 1.
Restore `192.168.40.99`, move the label printer's reservation to
`192.168.40.22`, then confirm that 29 staff leases remain available.

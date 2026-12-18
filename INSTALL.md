# Install, update and versions

Back to the [README](README.md).

## The computer

The DAQ computer is an Ubuntu computer: Ubuntu 24.04 LTS or newer (Python 3.12 or 3.13; PyPI has the pinned versions of `requirements.lock` for Python 3.11–3.13). Ubuntu 22.04 has Python 3.10, too old: install `python3.11` and `python3.11-venv` (deadsnakes PPA) and run `PYTHON=python3.11 ./setup.sh`, `sudo PYTHON=/usr/bin/python3.11 ./build.sh`. Once, what the scripts need:

```bash
sudo apt install git python3-venv build-essential libboost-dev
git clone git@github.com:Eclipsedclaw/Vx27webDAQ.git
cd Vx27webDAQ
```

## Install

1. Once, as your normal user (no sudo), set up this folder: the exact packages of `requirements.lock` from PyPI into `wheels/`, and the Python environment `VX27_ENV/`:

   ```bash
   ./setup.sh
   ```

2. Once, the CAEN libraries (FELib v1.4.0 and Dig2 v1.9, open source from CAEN's GitHub, pinned in the script) into `caen/`, as your normal user (no sudo; about 10 minutes with `--jobs 4`):

   ```bash
   ./caen_libs.sh                    # --jobs N, --with-boost DIR (see --help)
   ```

   Or install CAEN FELib and CAEN Dig2 from CAEN's site and give their folder on the Settings page (an admin does: its libraries run as the service account, so the folder, the folders above it and its files must belong to root or to that account and must not be writable by others; otherwise the folder is not used and the page says why). Without them only the simulator runs.

3. The first build: it goes to `/opt/Vx27webDAQ` (with the CAEN libraries), adds the command `vx27webdaq`, installs the systemd service `vx27webdaq` that runs the server as the account you name (the one that writes the data folder), and makes the first admin account:

   ```bash
   sudo ./build.sh --service-user ACCOUNT --admin NAME
   ```

4. Every update: `git pull`, then `sudo ./build.sh` (a run that is going goes on; `./setup.sh` first when `requirements.lock` changed). Check a build with `./run_tests.sh --build /opt/Vx27webDAQ`; `BUILD_INFO` says its version, git commit and CAEN libraries.

5. Accounts from the command line, as the service account: `sudo -u ACCOUNT vx27webdaq user add alice --role operator` (also `user list`, `user password NAME`, `user role NAME ROLE`, `user remove NAME`). Passwords are set by an admin (Users page, or this command); each user can change their own (account menu, top right).

6. The service: `sudo systemctl status vx27webdaq`, `sudo systemctl restart vx27webdaq`, `sudo journalctl -u vx27webdaq`. Remove everything: `sudo systemctl disable --now vx27webdaq; sudo rm -rf /opt/Vx27webDAQ /usr/local/bin/vx27webdaq /etc/systemd/system/vx27webdaq.service`.

To try the page from this folder without the service, as yourself: `./run_web.sh serve --port 8771` (your own settings and accounts; turn on the simulator on the Settings page to run without boards).

## Boards on USB

Each board is reached over Ethernet or over its USB-C port (USB 3.1 Gen1, up to 280 MB/s; one cable per board, into a USB 3 port of the DAQ computer), and one crate may mix both. On the Configuration page set the board's **connection**: *Ethernet* with its IP address (factory default 192.168.0.254), or *USB* with its PID, the number on the board's label (e.g. 16218), which gives the address `dig2://caen.internal/usb/16218`. The link carries only the commands and the data: the CLK and TRG cables between the boards stay the same. Each board may be in the configuration once: the board check finds a board that is there twice (once per link) by its serial.

Over USB a board is a small IPv6 network on the cable. CAEN FELib talks to `fda7:cae0:H:L::1`, H:L being the PID in hexadecimal (16218 = 0x3f5a, so `fda7:cae0:0:3f5a::1`; the page shows it under the PID); on Linux a board with a second USB interface sends its data over `fda6:cae0:H:L::1`. The DAQ computer therefore needs the board's USB network interfaces up, with IPv6:

1. With the board on and plugged in, `ip -br link` shows one or two new interfaces (names like `enx…` or `usb0`; `sudo dmesg | tail` names the driver: `rndis_host`, `cdc_ether` or `cdc_ncm`).
2. `ip -6 addr` shows an address starting with `fda7:cae0:` on one of them, and `ping -6 -c 3 fda7:cae0:0:3f5a::1` (the board's address) answers. Then **Check boards** on the Run page.
3. If not, the interfaces are down or take no IPv6 setup. A desktop Ubuntu (NetworkManager) normally brings them up by itself (IPv6: Automatic). On Ubuntu Server (netplan) a file such as `/etc/netplan/60-caen-usb.yaml`, then `sudo netplan apply`:

   ```yaml
   network:
     version: 2
     ethernets:
       caen-usb:
         match:
           driver: ["rndis_host", "cdc_ether", "cdc_ncm"]
         accept-ra: true
         link-local: [ipv6]
         mtu: 15000
         optional: true          # the computer does not wait for these at boot
   ```

   **Not yet tried with our boards:** steps 1–3 follow CAEN's library (the addresses above) but the computer's side has not been seen working yet. Check it at the first USB connection and correct this section.

**Speed:** CAEN reached 280 MB/s over USB 3 on Linux with an MTU of 15000; with Linux's usual 1500 it is much less (WaveDump2 manual, ch. 19). `ip link` shows the MTU, `sudo ip link set dev IFACE mtu 15000` sets it until the board is plugged in again (lasting: `mtu` in the netplan file).

**Other forms:** the connection *address as typed* keeps any address CAEN FELib takes: `dig2://caen.internal/usb?pid=PID`, the older `dig2://usb:PID`, a name instead of an IP address, and CAEN's options after `?`, e.g. `dig2://192.168.0.72?cmdtimeout=10` (each command to the board gives up after 10 s; by default CAEN FELib waits without a limit, and a board whose link breaks is noticed only after about a minute). Check boards, Send to boards and the manual controller use `cmdtimeout=10` by themselves when the address has none; a run uses the address as it is.

## Upgrading from ALAB DAQ

For v0.0.18 or older (the project was renamed in v0.0.19): in the old clone, `git remote set-url origin git@github.com:Eclipsedclaw/Vx27webDAQ.git`, `git pull`, then `./setup.sh` (the environment is now `VX27_ENV/`; `rm -rf ALAB_ENV` afterwards) and `sudo ./build.sh`. The first build takes the account and port of the old service `alab-daq-web`, stops and removes it and its command, and installs `vx27webdaq` in `/opt/Vx27webDAQ`; the server moves the service account's `~/.config/alab_daq` and `~/.local/state/alab_daq` (settings, accounts, the configuration being edited, the run being followed) to `vx27webdaq`, and each browser keeps its choices. Everyone signs in once more. The data folder `/NAS/ALAB_DAQ_DATA` and the data files' formats stay as they were. Then `sudo rm -rf /opt/ALAB_DAQ_WEB` (build.sh says so).

## Versions and git

vMAJOR.MINOR.PATCH (on the page, top left; in `vx27webdaq --version`, `BUILD_INFO`, every `run.json` and every data file's header). Every change adds 1 to PATCH; MINOR and MAJOR change only when you choose so. Each version is one commit with the tag `vX.Y.Z`, and [CHANGELOG.md](CHANGELOG.md) says what changed. `version.sh` never pushes: `git push origin BRANCH --tags` sends the commits and tags to GitHub when you choose. `./version.sh` shows the version; `./version.sh minor -m "..."`, `./version.sh major -m "..."`, `./version.sh commit` (after changing the number in `src/vx27webdaq/__init__.py` by hand).

**Only the code, the scripts and their documents are in git**, never data: `.gitignore` keeps out the Python environment, the downloaded packages, the CAEN libraries, the test files, and every data file wherever it lands (`*.raw`, `*.root`, `*.evt`, `*.log`, `data/`, `runs/`, run records, configurations saved into this folder), and `./run_tests.sh` fails if git tracks anything else or a file over 200 kB. `git status --short --ignored` shows what is kept out.

## The folders

| Path | Content | Details |
|---|---|---|
| `setup.sh`, `caen_libs.sh`, `build.sh`, `run_web.sh`, `run_tests.sh` | setup, the CAEN libraries, build and service, start (or the account commands), tests | each script's `--help` |
| `version.sh`, `CHANGELOG.md` | the version number and what changed in each version | above |
| `src/vx27webdaq/core/` | no web: the data format, the configuration and every board's parameters, ROOT conversion, event building | [core/README.md](src/vx27webdaq/core/README.md) |
| `src/vx27webdaq/daq/` | the DAQ program: one run of all boards, a board through CAEN FELib, the simulated boards | [daq/README.md](src/vx27webdaq/daq/README.md) |
| `src/vx27webdaq/web/` | the server and the page | [web/README.md](src/vx27webdaq/web/README.md) |
| `tests/` | automatic tests | [tests/README.md](tests/README.md) |
| `docs/` | how it works, explained for kids (also copied into the build) | [docs/HOW_IT_WORKS_FOR_KIDS.md](docs/HOW_IT_WORKS_FOR_KIDS.md) |
| `wheels/`, `VX27_ENV/`, `caen/` | made by `setup.sh` and `caen_libs.sh` (not in git) | |

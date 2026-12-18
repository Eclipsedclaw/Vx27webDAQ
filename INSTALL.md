# Install, update and versions

Back to the [README](README.md).

## A new DAQ computer, step by step

**The computer:** Ubuntu 24.04 LTS (Python 3.12) or 26.04 LTS (Python 3.14), desktop or server, on a usual 64-bit PC (x86_64); an account that may use sudo; the internet during the setup (github.com, pypi.org, files.pythonhosted.org; behind a proxy, `export https_proxy=http://PROXY:PORT` first). PyPI has every pinned package for Python 3.11–3.14; the code is tested on 3.11 here, and step 5 runs every test on your computer's Python before anything is installed. Each step says how to see that it worked: go on only then. Ubuntu 22.04 has Python 3.10, too old: install `python3.11` and `python3.11-venv` (deadsnakes PPA), then put `PYTHON=/usr/bin/python3.11` before `./setup.sh` and after `sudo` in `sudo PYTHON=/usr/bin/python3.11 ./build.sh …`.

1. **System packages**, once (sudo). `openssh-server` lets everyone reach the page through ssh (Ubuntu Desktop has no ssh server until then; if the firewall ufw is on, also `sudo ufw allow OpenSSH`):

   ```bash
   sudo apt update
   sudo apt install git python3-venv build-essential libboost-dev openssh-server
   ```

   Check: `/usr/bin/python3 -V` says 3.11 or newer.

2. **The code**, as your normal user (no sudo in steps 2–5), in your home folder on this computer's own disk (`sudo ./build.sh` reads the folder as root, which a home folder on a network share may refuse). HTTPS needs no GitHub account; the newest version is on the branch `develop`:

   ```bash
   git clone -b develop https://github.com/Eclipsedclaw/Vx27webDAQ.git
   cd Vx27webDAQ
   ```

   Check: `git log -1 --oneline` names the newest version (vX.Y.Z), the one GitHub shows for `develop`.

3. **The Python packages**: the exact versions of `requirements.lock` from PyPI into `wheels/`, and the Python environment `VX27_ENV/`. It uses `/usr/bin/python3`, the Python that build.sh uses, also when conda or another Python comes first in your PATH:

   ```bash
   ./setup.sh
   ```

   Check: the last line says `Setup done`.

4. **The CAEN libraries** FELib v1.4.0 and Dig2 v1.9 (open source from CAEN's GitHub, pinned in the script) into `caen/`, about 10 minutes:

   ```bash
   ./caen_libs.sh --jobs 4           # --with-boost DIR (see --help)
   ```

   Check: `ls caen/lib` shows `libCAEN_FELib.so` and `libCAEN_Dig2.so`. If it fails, the end of the build log it names says why. CAEN tests Dig2 with GCC 13–15 and Boost up to 1.87 (Ubuntu 24.04 has Boost 1.83; 26.04 has 1.90, not yet tried): if the errors are in Boost's files, unpack Boost 1.87 from boost.org (only its headers are used, nothing to compile) and run `./caen_libs.sh --jobs 4 --with-boost ~/boost_1_87_0`. (Or install CAEN FELib and CAEN Dig2 from CAEN's site and give their folder on the Settings page: an admin does, and the folder, the folders above it and its files must belong to root or to the service account and must not be writable by others, else the page says why and does not use it. Without the libraries only the simulator runs.)

5. **The tests**, with simulated boards (no hardware, about 3 minutes):

   ```bash
   ./run_tests.sh
   ```

   Check: the last line says `OK`.

6. **The service account and the data folder** (sudo). The server and the DAQ program run as one normal account, never root, and it writes the data: your own account, or a lab account made for it (`sudo adduser daq`). The data and the run records go to `/NAS/ALAB_DAQ_DATA` (the lab's NAS) unless you choose other folders on the page (Configuration: *data folder*; Settings: *save folder*). The server never makes that folder itself, so that a NAS that is not mounted does not fill the local disk: make it, or mount the NAS there, and let the account write in it:

   ```bash
   sudo mkdir -p /NAS/ALAB_DAQ_DATA
   sudo chown ACCOUNT: /NAS/ALAB_DAQ_DATA
   sudo -u ACCOUNT test -w /NAS/ALAB_DAQ_DATA && echo writable
   ```

   Check: it says `writable`.

7. **The build and the service** (sudo): the build in `/opt/Vx27webDAQ` (with the CAEN libraries of step 4), the command `vx27webdaq`, the systemd service `vx27webdaq` that runs the server as ACCOUNT on port 8770 of this computer only, and the first admin account NAME (it asks for a password, at least 8 characters):

   ```bash
   sudo ./build.sh --service-user ACCOUNT --admin NAME
   ```

   Check: it says `The service vx27webdaq runs`; then, as yourself, `./run_tests.sh --build /opt/Vx27webDAQ` ends with `OK`.

8. **The page**, from your own computer (keep the ssh open while you use the page):

   ```bash
   ssh -L 8770:localhost:8770 YOU@DAQ-COMPUTER
   ```

   Then open http://localhost:8770 and **Sign in** as NAME. Check: the top left shows the version of step 2. The server listens only on the DAQ computer itself: someone far away needs ssh to it (through the lab's VPN or gateway), nothing else.

9. **The boards.** Over Ethernet the DAQ computer needs an address in the boards' network on the port to their switch: the boards are at 192.168.0.x (CAEN's factory address 192.168.0.254; the lab's at .72, .75, .85), the lab's other computers at 192.168.1.x. For example `sudo ip addr add 192.168.0.10/24 dev ETH` (ETH from `ip -br link`; until the next reboot: lasting in the desktop's network settings, or netplan on a server). Check: `ping -c 3 192.168.0.72` answers. Over USB: [Boards on USB](#boards-on-usb). Then the Run page: **Check boards**, and [the first session with the boards](src/vx27webdaq/daq/README.md#the-labs-boards).

## Update, accounts and the service

- Every update: `git pull`, then `sudo ./build.sh` (a run that is going goes on; `./setup.sh` first when `requirements.lock` changed, `./caen_libs.sh` again when the CHANGELOG says the CAEN versions changed). Check a build with `./run_tests.sh --build /opt/Vx27webDAQ`; `BUILD_INFO` says its version, git commit and CAEN libraries.
- Accounts from the command line, as the service account: `sudo -u ACCOUNT vx27webdaq user add alice --role operator` (also `user list`, `user password NAME`, `user role NAME ROLE`, `user remove NAME`). Passwords are set by an admin (Users page, or this command); each user can change their own (account menu, top right).
- The service: `systemctl status vx27webdaq`, `sudo systemctl restart vx27webdaq`, `sudo journalctl -u vx27webdaq`. Remove everything: `sudo systemctl disable --now vx27webdaq; sudo rm -rf /opt/Vx27webDAQ /usr/local/bin/vx27webdaq /etc/systemd/system/vx27webdaq.service`.
- To try the page from this folder without the service, as yourself: `./run_web.sh serve --port 8771` (your own settings and accounts; turn on the simulator on the Settings page to run without boards).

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

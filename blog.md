# Engineering journal

## 2026-08-12 — Raspberry Pi access setup

- Confirmed the Raspberry Pi SSH target. An initially supplied address was a typo.
- Created a dedicated local Ed25519 keypair for the Pi.
- The Pi's relay board is reported as red on channel 3, yellow on channel 2, and green on channel 1. This mapping has not yet been inspected or hardware-validated.
- No relay commands have been sent.
- Installed the dedicated public key in the Pi account and verified non-interactive key-only SSH from this Mac with `BatchMode=yes`.
- Verified non-interactive SSH to the Pi account.

## 2026-08-12 — Waveshare relay bring-up

- Identified the board as the Waveshare RPi Relay Board (UPC `712321342409`). Official mapping: CH1 = BCM26, CH2 = BCM20, CH3 = BCM21; relay inputs are active-low.
- Pi inspection: Raspberry Pi 3 Model B Plus Rev 1.4, Debian 13 (`trixie`), aarch64, Python 3.13.5. `pinctrl`, `gpiod`, `gpiozero`, and `RPi.GPIO` were already installed; WiringPi was not installed or needed.
- With the traffic light unplugged, dry-tested CH1 alone and CH2+CH3 together. The operator confirmed relay clicks and the matching indicator LEDs. All pins were returned to output-high/OFF.
- Before mains testing, the operator confirmed secure, enclosed wiring and hands clear. Reported lamp load is 6.5 VA per lamp at 120 VAC (about 0.054 A per channel).
- Ran the authorized cumulative one-second sequence: green; green+yellow; green+yellow+red; green+yellow; green; all off.
- The remote command completed successfully. Final readback: BCM26, BCM20, and BCM21 were all output-high/OFF. Visual behavior of the mains-powered lamps still requires operator confirmation.
- Operator confirmed the mains-powered light sequence worked perfectly. This validates the reported color mapping end to end: CH1/BCM26 = green, CH2/BCM20 = yellow, CH3/BCM21 = red.

## 2026-08-12 — Temporal web controller design

- Chose a Mac-local FastAPI and vanilla-JavaScript UI, with a single Python worker on the Pi. The local Temporal development server runs on the Mac with repo-local SQLite persistence.
- Replaced the initial long-running Workflow proposal with Temporal Standalone Activities after reviewing the current Public Preview documentation. Local CLI 1.8.1 includes Server 1.31.2; the Python SDK requires 1.23.0 or newer.
- Locked a DRY contract: one generic `set_light(color, on)` Activity, one `get_light_state()` Activity, one color-to-GPIO mapping, and one reusable UI control.
- GPIO readback is authoritative. The UI waits for Pi confirmation, serializes commands, and uses up to three retries for absolute idempotent writes.
- Worker startup and graceful shutdown force all three channels off.
- Added `spec.md`, the Python project baseline, and the first intentionally failing domain tests.
- Implemented the controller with a shared Python 3.13-compatible package, FastAPI, vanilla HTML/CSS/JavaScript, and Temporal Python SDK. The final local gate passed Ruff, formatting, strict mypy, JavaScript syntax validation, and 16 tests.
- The first local Temporal approach bound CLI `start-dev` to the Mac's private address. Both the Mac client and Pi worker later failed because the CLI advertised internal frontend/matching addresses as `127.0.0.1` random ports. Official CLI source confirmed `WithStaticHosts` hardcodes internal services to localhost while non-frontend services bind to the configured frontend IP. This approach was abandoned rather than exposing the unauthenticated dev server broadly.
- Switched to a Temporal Cloud namespace at the operator's request. A Cloud API key is stored only in git-ignored `.env`; the same file was copied to the Pi with mode `600`. `.env.example` contains only a placeholder.
- Initial Cloud connection on macOS failed with `NativeCertsNotFound`. Added an explicit `certifi` CA bundle through `TLSConfig`, shared by Mac and Pi.
- Deployed the package to the Pi with Python 3.13.5, `uv` 0.12.3, and Temporal SDK 1.31.0. Worker startup forced all relays off.
- Live Cloud verification succeeded: Mac `GET /api/lights` dispatched the `get_light_state` Standalone Activity, the Pi worker executed it, and the response confirmed `red=false`, `yellow=false`, and `green=false`. No state-changing Cloud Activity has been sent yet.
- After the operator reconfirmed mains safety and hands clear, browser-tested the actual green UI control. It dispatched green ON through Temporal Cloud, waited for the UI's Pi-confirmed `On` state, held for two seconds, then dispatched green OFF and waited for Pi-confirmed `Off`. Final API readback confirmed all three colors false/off. Physical illumination still requires operator confirmation.
- The Pi was later power-cycled and the foreground worker had to be restarted manually. Decided to install it as a `systemd` service running as the Pi account, after `network-online.target`, with `Restart=on-failure`, the existing mode-600 `.env`, and graceful SIGINT shutdown so lifecycle hooks force all relays off.
- Installed and enabled the Pi `systemd` service; it became active with no warning-level journal entries. An initial verification found all three relays on, which the operator confirmed was caused by intentional UI commands rather than stale replay. A controlled `systemctl restart` then validated the safety contract: the service returned active and BCM26/20/21 all read output-high/off.

## 2026-08-12 — Aggregate Workflow listening-mode design and local validation

- Grilled the listening-mode behavior one decision at a time. The Mac FastAPI process owns an explicitly enabled mode; browser refreshes do not stop it, but Mac app restarts return to Manual mode and all off.
- Locked namespace-wide aggregation with independent colors: any Running run lights yellow; any Completed run inside a 60-second window lights green; any Failed, Timed Out, Canceled, or Terminated run inside that window lights red. Continued-As-New is excluded as a terminal status, so its replacement run drives yellow.
- Clear is a local acknowledgement watermark rather than a Temporal mutation. It hides terminal runs closed before the clear time while running work remains visible. New terminal results can light again.
- Chose a two-second Visibility poll and three consecutive failures before requesting all off. GPIO commands are dispatched only when desired aggregate state differs from Pi-confirmed state; failed hardware commands remain unapplied and retry on the next poll.
- Replaced the single-color write path with one DRY `set_lights` Standalone Activity carrying the full red/yellow/green snapshot. The Pi still switches the three GPIO pins sequentially within that Activity, but separate commands cannot interleave.
- Added a server-owned coordinator, three count-only Visibility queries, listener lifecycle endpoints, safe startup/shutdown behavior, and UI mode/count/clear controls. The automated gate passed Ruff, formatting, strict mypy, JavaScript syntax, and 27 tests.
- Browser-tested against a temporary hardware-free in-memory server. The first Start/Stop pass exposed a stale footer message after returning to Manual mode; fixed it, then verified Start produced representative counts `running=2`, `completed=4`, `failed=1`, all three listener-owned controls appeared on, and Stop restored all-off Manual mode.
- No live listener command was sent to Temporal Cloud or the Raspberry Pi during this implementation pass. The existing Mac server and Pi worker have not yet been restarted or deployed with the new batch Activity.

## 2026-08-13 — Mac services paused

- Paused the project to work elsewhere. Read-only checks found no TrafficLight web server on TCP 8000, no local Temporal server on TCP 7233, and no ngrok agent UI on TCP 4040; no project service needed to be terminated.
- Left the Raspberry Pi `systemd` worker unchanged. The listening-mode code remains local and undeployed.

## 2026-09-25 — Code Exchange publication prep

- Reworked the README around architecture, requirements, setup, operation, and hardware-free checks, following the structure of the author's Durable Trivia Code Exchange entry.
- Replaced personal Cloud, Pi account, and local network details in public-facing examples and the service template. Redacted those details from older journal entries while preserving the implementation history.
- Added an MIT license, matching the author's existing public repositories and the Code Exchange acceptance criteria.
- Removed the obsolete `just temporal` target: the older CLI dev server in this project did not support the remote Pi setup, and exposing it on all interfaces was unnecessary.
- Current Temporal documentation says Standalone Activities are generally available in Temporal Cloud; the earlier Public Preview note was stale.
- Live Cloud and physical hardware verification of the listening-mode code remain outstanding.
- Verified the offline source and wheel builds; the wheel contains the HTML, CSS, JavaScript, and MIT license. The project lockfile needs a repo-local Git ignore exception because the author's global Git ignore excludes `uv.lock`.

## 2026-09-25 — Pi-owned Workflow health monitor

- Interviewed the operator about status semantics. The Pi should monitor independently at boot; the UI should run on the Pi behind an SSH tunnel; all Workflows in the configured namespace contribute. Green means healthy Running or Completed within 60 seconds. Yellow means an active Activity, Workflow Task, or whole-Workflow retry. Red means a Failed, Timed Out, Canceled, or Terminated run within 60 seconds, or three failed pending attempts. Colors are independent.
- A failed Workflow attempt shows yellow and red while its next run retries; successful recovery clears that red. Recent terminal green/red can be acknowledged in the UI, and the acknowledgement survives Pi restart during its 60-second window.
- Kept normal GPIO writes as complete-state Standalone Activities to preserve the Code Exchange example. A single Pi authority serializes GPIO and invalidates queued commands after local fallback or mode changes. Cloud monitor failure shows red locally after three failed polls; Manual mode works through local GPIO during an outage.
- Combined the monitor, worker, and web UI in the Pi entrypoint. The web client connects lazily so the UI can start during an outage; the worker uses a separate eager client because the Python SDK does not allow a lazy client for Workers. The service template now starts the combined entrypoint.
- The relay command fence uses a new random token for each process and each local override. A queued command from before a Pi restart cannot match the new process; every Activity now requires the shared relay authority.
- The Pi drives all GPIO channels off before setting up either Cloud client. The local gate passed Ruff, formatting, strict mypy, JavaScript syntax, and 33 fake-backed tests.
- Automated verification uses fake GPIO and Temporal clients. The feature has not been deployed to the Pi or verified against live Temporal Cloud; physical color behavior and retry classification remain unverified.

## 2026-10-08 — Pi and Temporal Cloud smoke tests

- Installed the committed monitor on the Pi at its existing service path, retaining the previous checkout as `/home/shy/traffic-light-previous`. The first service start failed with `203/EXEC` because the staged virtualenv launcher still named the staging path; rebuilding the installed package at its final path fixed it.
- The Pi test gate passed Ruff, formatting, strict mypy, and 33 tests before rollout. The service started in Monitoring mode, polled Cloud successfully, served the page and JavaScript on `127.0.0.1:8000`, and was reachable through an SSH tunnel.
- Manual-mode tests drove green, yellow, red, and all three together. API confirmation matched active-low GPIO readback. A service restart returned to Monitoring with all pins off.
- Controlled Cloud Workflows verified green while Running and for a recent Completed run; Activity retry yellow, red after three failed Activity attempts, and both clearing after recovery; terminal Failed red and a Cloud run link; and clear acknowledgement surviving a service restart.
- The first whole-Workflow retry test exposed a real classifier bug: Temporal Cloud returned an empty Visibility `first_run_id` for both runs. The first history event contained the retry initiator and `first_execution_run_id`. The classifier now reads that event for running retries and terminal recovery matching; a regression test also protects unrelated runs that reuse a Workflow ID. A second live retry test showed yellow and red during the retry, then both cleared after success. The updated local gate passed 34 tests.
- A controlled Workflow Task failure lit yellow. The 20-second capped test recorded only one Workflow Task failure before termination, so live red after three failed Workflow Task attempts remains unverified. Exact 60-second expiry and a namespace near 25 concurrent Workflows also remain unverified. The terminated test result was cleared and all three pins read high/off.
- A cold reboot from Manual mode with every light off returned to Monitoring automatically. On this boot, systemd started the enabled service 34 seconds after the Pi's reported boot time and the web app was ready about 42 seconds after boot. A subsequent Cloud poll succeeded and BCM26/20/21 read output-high/off. Temporary smoke-test scripts were removed; the prior checkout remains on the Pi for rollback.

## 2026-10-08 — Direct LAN access requested

- The operator requested access through `trafficlight.local:8000` or `192.168.1.61:8000` without an SSH tunnel. The existing Pi setting still binds the unauthenticated UI to `127.0.0.1`; the repo now documents how to opt into binding a trusted LAN address.
- Initial read-only inspection found Pi hostname `trafficLight`, Avahi active, and address `192.168.1.61`. Before the bind could be changed, SSH and ping to that address timed out from the same `192.168.1.0/24` LAN. A Mac mDNS lookup also failed while the Pi was unreachable. No live Pi configuration was changed; direct LAN access remains pending reachability.

## 2026-12-14 — Direct LAN access enabled

- The operator confirmed the Pi returned at `192.168.1.61` and chose `trafficlight.local` with two f's. `sudo apt update` completed against Debian and Raspberry Pi repositories; APT reported 159 available upgrades. No package upgrade ran.
- Avahi was active and advertised `trafficLight.local`. The Mac resolved `trafficlight.local` to `192.168.1.61`.
- Changed only `TRAFFIC_LIGHT_WEB_HOST` in the Pi's mode-600 `.env` from `127.0.0.1` to `192.168.1.61`, then restarted `traffic-light-worker`. The service stayed active and bound `192.168.1.61:8000`.
- From the Mac, both `http://192.168.1.61:8000/api/listener` and `http://trafficlight.local:8000/api/listener` returned HTTP 200. The page and JavaScript also returned HTTP 200 through the mDNS name. The status showed Monitoring mode, no Cloud error, and all lights off. Other LAN clients were not tested. The UI has no login, so any client that can reach port 8000 on that LAN can operate it.

## 2026-12-14 — Port-free LAN access and startup UI fix

- The operator requested access without `:8000` and reported light buttons stuck on “Please wait…” in Monitoring mode. The API returned a current status and GPIO state. The JavaScript set `commandPending=true` before its first status request and did not clear it after a successful Monitoring response. The startup path now clears that flag in `finally`; a local DOM simulation showed “Monitor owns light” and an enabled mode switch.
- Port 80 was free, but the Pi account received `PermissionError: [Errno 13] Permission denied` when it tried to bind directly. Added an optional systemd drop-in with `AmbientCapabilities=CAP_NET_BIND_SERVICE`; `systemd-analyze verify` accepted the unit. Changed the Pi's mode-600 `.env` to `TRAFFIC_LIGHT_WEB_PORT=80` and reinstalled the package with the fixed JavaScript.
- The service started on `192.168.1.61:80`, and both `http://trafficlight.local/api/listener` and `http://192.168.1.61/api/listener` returned HTTP 200 from the Mac. A Pi reboot kept the service enabled and active on port 80. Monitoring reported no Cloud error, and BCM26/20/21 read output-high/off. The browser tab needs a reload to run the fixed JavaScript. Other LAN clients remain untested.

## 2026-12-14 — Pi SSH key rotation and hybrid key exchange

- The Mac's system SSH configuration placed `ecdh-sha2-nistp256` ahead of hybrid post-quantum key exchanges. A live Pi connection negotiated that classical algorithm before the change.
- Added a Pi-specific SSH client entry for `192.168.1.61` and `trafficlight.local` that uses `mlkem768x25519-sha256` with `sntrup761x25519-sha512` as the next choice. Both names now use the existing verified IP host-key record. A live connection to each name negotiated `mlkem768x25519-sha256`.
- Generated a new dedicated unencrypted Ed25519 login key at `~/.ssh/traffic_light_2026_ed25519` for automated access, as requested. Its fingerprint is `SHA256:QL4UMcw4sumQAuPMfu1fCvtQ3JguMnrKRjIu86DW5j4`.
- Added and tested the new key before replacing the Pi's `authorized_keys`. The old key failed a public-key-only login after removal. Removed the old local keypair and verified new-key login by both names. Ed25519 authentication remains classical; hybrid post-quantum key exchange protects session confidentiality.

## 2026-12-14 — Pi package upgrade and reboot follow-up

- The operator reported errors from `sudo apt upgrade`. Apt logs showed `tzdata_2026f-0+deb13u1_all.deb` failed during decompression. The cached archive's SHA-256 was `570b7a79e30228370033c137125c61470caff8eeeab8f1b0f599b5bbc5bf9504`, while apt metadata expected `2c1c561091402883430d0d47c57a3c0aa00b44afc8a6239265065a87211a5c11`.
- Removed only that cached archive, ran `apt-get update`, `apt-get upgrade`, and `apt-get full-upgrade`. Both upgrade commands exited 0. `dpkg --audit` and `apt-get check` found no package issue, and apt reported zero pending upgrades. Before reboot, `traffic-light-worker`, SSH, and the HTTP UI were active.
- Rebooted the Pi to activate the updated kernel and firmware. The Pi did not return at `192.168.1.61` during several minutes of SSH, HTTP, ping, and ARP checks. A LAN scan found no device with the Pi's verified SSH host key at the other active addresses. Post-reboot package, kernel, and application state remain unverified. Local boot or network inspection is required.
- The operator later reported the Pi was back online. A follow-up check found kernel `6.18.65+rpt-rpi-v8`, boot time `2026-12-14 13:15:19`, active SSH and `traffic-light-worker`, zero failed systemd units, a clean dpkg audit and apt dependency check, and zero pending upgrades. The listener API returned HTTP 200 with `listening: true` and no Cloud error. The Pi retained `192.168.1.61`.

## 2026-12-14 — Namespace label in the web UI

- Added the configured Temporal namespace to the listener status response and showed it under the Workflow monitor heading in Monitoring and Manual modes. The browser inserts the API value as text, so a namespace name cannot inject HTML.
- Local Ruff, formatting, strict mypy, 34 tests, and JavaScript syntax checks passed. The Pi's installed package and source tree received the same files; the previous copies remain in `/home/shy/traffic-light-namespace-backup.rTVmHM`. After a service restart, the live API returned `namespace: misc-shy-projects.a2dd6`, `listening: true`, and `error: null`. The page and script served the new label, and the service stayed active without startup errors.

## 2026-12-14 — Web UI copy cleanup

- Removed the `Temporal Standalone Activities` eyebrow, the duplicate Workflow description and lede, and the healthy `Monitoring Temporal Workflows` footer message. The footer remains available for connection and command errors or progress.
- In Monitoring mode, hid manual light buttons and the manual refresh action. In Manual mode, hid stale monitor counts, Workflow lists, and the disabled clear action. Empty retry and error lists no longer show `None`; they appear only when a Workflow needs them.
- JavaScript syntax, Ruff, formatting, strict mypy, and 34 tests passed. Updated only the Pi's static assets without restarting the service. The previous files remain in `/home/shy/traffic-light-copy-backup.S353gp`. The live page served the shorter copy, and the monitor API returned `namespace: misc-shy-projects.a2dd6`, `listening: true`, and `error: null`.

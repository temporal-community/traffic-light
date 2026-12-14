# Temporal Traffic Light

A physical traffic light for a Temporal Cloud Namespace. The Raspberry Pi monitors Workflow status and updates the lights automatically. Its web page lets you switch to manual control.

![The three-light traffic signal used for this project](docs/traffic-light.jpg)

The Pi lists Workflow Executions in the configured Namespace every five seconds. It inspects running executions for Activity and Workflow Task retries. It also recognizes Workflow Execution retries when a Retry Policy is configured. [Workflows do not retry by default](https://docs.temporal.io/encyclopedia/retry-policies).

A light change is one job, so it needs no coordinating Workflow. The Pi starts one [Standalone Activity](https://docs.temporal.io/standalone-activity) with the complete target state. If Temporal retries it, writing that state again leaves the relays in the same state. The Pi uses local GPIO during Cloud outages.

![Pi web UI monitoring the configured Namespace, with a recent poll and all three lights off](docs/monitoring-ui.png)

| Light | Relay | BCM GPIO | Meaning |
| --- | --- | ---: | --- |
| Green | CH1 | 26 | A Workflow is running without a retry, or one completed in the last 60 seconds |
| Yellow | CH2 | 20 | An Activity, Workflow Task, or Workflow Execution is retrying |
| Red | CH3 | 21 | A recent Workflow failed, timed out, was canceled or terminated. Red also marks three failed attempts in a running Activity or Workflow Task, or three missed Cloud polls. |

Lights are independent. A healthy Workflow can light green while another retries in yellow. A failed Workflow attempt can light red and yellow together while its retry runs. Red clears if the retry succeeds. With no matching Workflows, every light is off.

## What you need

- A Raspberry Pi with a [Waveshare RPi Relay Board](https://www.waveshare.com/wiki/RPi_Relay_Board) wired to CH1/CH2/CH3 as shown above. The code uses active-low relays and `/usr/bin/pinctrl`.
- Three lamps, or three LEDs with suitable current-limiting resistors. The LEDs can replace the full traffic light without a code change.
- A [Temporal Cloud](https://cloud.temporal.io/) Namespace that allows API key authentication.
- Python 3.13 or 3.14 and [uv](https://docs.astral.sh/uv/) on the Pi.
- SSH access to the Pi from a browser machine.

The photographed build also uses a [MEAN WELL RS-15-5](https://www.digikey.com/en/products/detail/mean-well-usa-inc/RS-15-5/7706168) 5 V, 3 A AC/DC power supply, a [Littelfuse 0215001.TXP](https://www.digikey.com/en/products/detail/littelfuse-inc/0215001-TXP/3305683) 1 A, 250 VAC, 5 × 20 mm time-delay fuse, and a [Qualtek 411007-01](https://www.digikey.com/en/products/detail/qualtek/411007-01/13687868) grounded NEMA 5-15P power cord with three conductors and stripped ends.

> **Electrical safety:** The relay board can switch mains voltage. Disconnect power before wiring it, use a suitable enclosure, and have a qualified person check the fuse holder, cord strain relief, protective earth, and lamp wiring. The service drives all channels off at startup and graceful shutdown. Software cannot replace electrical safeguards.

### Circuit diagrams

Both versions use the same control wiring. Mount the relay board on the Pi's 40-pin header and install its `Relay_JMP` jumpers. Each channel closes its normally open (`NO`) contact when the corresponding light turns on. Leave `NC` unused.

```text
Pi 40-pin header → Waveshare RPi Relay Board (Relay_JMP installed)
  BCM26, pin 37 → CH1 controls green
  BCM20, pin 38 → CH2 controls yellow
  BCM21, pin 40 → CH3 controls red
```

**120 V traffic signal:** This diagram shows the current wiring for the photographed build. The lamps are rated 120 V and 6.5 VA each. The [RS-15-5 datasheet](https://www.meanwell.com/Upload/PDF/RS-15/RS-15-SPEC.PDF) identifies its numbered terminals.

```text
Qualtek cord black (hot) ── 1 A fuse in rated holder ── fused hot bus
  ├── RS-15-5 terminal 1 (AC/L)
  ├── CH1 COM ── CH1 NO ── green lamp  ──┐
  ├── CH2 COM ── CH2 NO ── yellow lamp ──┼── neutral bus
  └── CH3 COM ── CH3 NO ── red lamp    ──┘

Qualtek cord white (neutral) ── neutral bus ── RS-15-5 terminal 2 (AC/N)
Qualtek cord green (earth) ── protective-earth point
  ├── RS-15-5 terminal 3 (FG)
  └── metal traffic-light housing and enclosure

RS-15-5 terminal 5 (+V) and terminal 4 (-V) ── Micro-USB power lead ── Pi
```

![Open traffic light housing showing lamp backs, power supply, and Raspberry Pi wiring](docs/traffic-light-interior.jpg)

Keep neutral, protective earth, and the RS-15-5's `-V` separate. The photo shows the installed components but does not show every connection.

**LED option without a traffic light:** Use three separate LEDs with the same relay board. Choose a resistor for each LED and its DC supply. The Pi needs its own suitable 5 V power source.

```text
LED supply:
  DC+ ──┬── CH1 COM ── CH1 NO ── resistor ── green LED  ── DC−
        ├── CH2 COM ── CH2 NO ── resistor ── yellow LED ── DC−
        └── CH3 COM ── CH3 NO ── resistor ── red LED    ── DC−
```

Keep LED power off the Pi's GPIO pins.

This design targets a small Namespace with fewer than 25 concurrent Workflows. It inspects each running execution, so API traffic rises with concurrency. [Visibility](https://docs.temporal.io/visibility) updates asynchronously: a state change may take longer than the five-second poll interval to reach the lights. Visibility reads share the Namespace’s Visibility rate limit. Each Standalone Activity start or retry counts as a [Cloud Action](https://docs.temporal.io/evaluate/cloud/actions).

## Set up on the Pi

1. Clone this repository and run `uv sync --frozen`.
2. Find the full Namespace ID (`<namespace>.<account>`) and gRPC endpoint (`<namespace>.<account>.tmprl.cloud:7233`) on the Namespaces page in [Temporal Cloud](https://cloud.temporal.io/). Create a [Namespace-scoped Service Account](https://docs.temporal.io/cloud/manage-access/service-accounts) with [Write permission](https://docs.temporal.io/cloud/manage-access/roles-and-permissions) for that Namespace, then [generate an API key](https://docs.temporal.io/cloud/api-keys) for the Service Account. Read permission alone cannot run the Activity Worker. Run `cp .env.example .env`, fill in the endpoint, Namespace ID, and API key, then run `chmod 600 .env`. Git ignores the file.
3. Allow the service account to set the three pins without an interactive password. Open `sudo visudo -f /etc/sudoers.d/traffic-light`, replace `YOUR_PI_USER`, and add:

   ```text
   YOUR_PI_USER ALL=(root) NOPASSWD: /usr/bin/pinctrl set 26 op dh, /usr/bin/pinctrl set 26 op dl, /usr/bin/pinctrl set 20 op dh, /usr/bin/pinctrl set 20 op dl, /usr/bin/pinctrl set 21 op dh, /usr/bin/pinctrl set 21 op dl
   ```

   Check it with `sudo visudo -cf /etc/sudoers.d/traffic-light`.

4. For a foreground run, use `uv run traffic-light-web`. The Pi worker, monitor, and web page run together. Stop it before installing the service below.
5. For startup on boot, replace `YOUR_PI_USER` and checkout paths in [`deploy/traffic-light-worker.service`](deploy/traffic-light-worker.service), then run:

   ```bash
   sudo cp deploy/traffic-light-worker.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now traffic-light-worker
   sudo systemctl status traffic-light-worker
   ```

By default, the web UI binds to `127.0.0.1:8000` on the Pi. From your computer, open an SSH tunnel:

```bash
ssh -L 8000:127.0.0.1:8000 YOUR_PI_USER@YOUR_PI_HOST
```

Then open <http://127.0.0.1:8000> locally. Keep the SSH session open while using the page.

If Cloud returns `Request unauthorized` just after you create a key, allow a few monitor polls for the key to propagate. If the error persists, check the endpoint, Namespace ID, API key, and Write permission.

For direct access from a trusted LAN, set `TRAFFIC_LIGHT_WEB_HOST` in the Pi’s `.env` to its LAN IPv4 address (for example, `192.168.1.61`) and restart `traffic-light-worker`. Then open <http://192.168.1.61:8000>. If the Pi’s hostname is `trafficlight` and its mDNS service is running, you can also open <http://trafficlight.local:8000>. Reserve the Pi’s address in your router so the service can bind to it after a reboot. The UI has no login: anyone on that LAN can switch modes and operate the lights.

To remove `:8000` from either LAN URL, set `TRAFFIC_LIGHT_WEB_PORT=80` in `.env`. Port 80 needs one extra permission for the non-root service account:

```bash
sudo install -D -m 644 deploy/traffic-light-lan-http.conf \
  /etc/systemd/system/traffic-light-worker.service.d/lan-http.conf
sudo systemctl daemon-reload
sudo systemctl restart traffic-light-worker
```

Then open <http://trafficlight.local> or <http://192.168.1.61>. The `.local` name uses mDNS, which needs support on the browser device and local network. The IP address works without mDNS if that device can reach the Pi.

## Use it

Monitoring is the default after every Pi restart. The web UI shows category counts, confirmed GPIO state, last successful poll, and links to retrying or failed Workflow runs in Temporal Cloud.

**Switch to manual** turns every light off and enables independent toggles. Manual changes normally use Standalone Activities. If Cloud is unreachable, the Pi applies the command locally and fences off delayed Activity commands. **Start monitoring** resumes the Namespace poll. **Clear recent results** acknowledges terminal green/red events without affecting active retries. The acknowledgement survives a Pi restart during the 60-second window.

After three failed Cloud polls, the Pi lights red locally and turns green and yellow off. The web page shows the monitor error. A successful poll restores the actual Namespace status.

## Develop without hardware

Tests use fake relays and clients. They do not access GPIO or Temporal Cloud:

```bash
uv sync --frozen
just check
```

See [`spec.md`](spec.md) for the behavior contract and [`blog.md`](blog.md) for implementation history. Live Pi and Cloud checks covered manual colors, healthy and completed Workflows, Activity retries, whole-Workflow retries, terminal failure, and clearing recent results across a service restart. Workflow Task retrying lit yellow. Its three-failure red threshold, exact 60-second expiry, and behavior near 25 concurrent Workflows remain unverified on live Cloud.

## License

[MIT](LICENSE).

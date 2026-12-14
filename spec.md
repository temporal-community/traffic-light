# Traffic light controller specification

## Goal

Display the health of every Workflow in one Temporal Cloud namespace on a
three-color Waveshare relay light. The Pi owns the monitor, GPIO worker, and
web UI. Monitoring starts automatically after every Pi boot; the
operator can switch to Manual mode in the web UI.

## Deployment boundary

- One Pi service hosts the Temporal Standalone Activity worker, monitor, and
  FastAPI UI. The computer used for browsing connects by SSH tunnel or a
  configured trusted LAN address.
- The UI binds to `127.0.0.1` by default and has no authentication. The
  operator may bind it to the Pi's LAN address for direct access from a trusted
  LAN; anyone on that LAN can operate the lights. An optional systemd drop-in
  grants `CAP_NET_BIND_SERVICE` when the operator selects port 80.
- The Pi reads a git-ignored, mode-600 `.env` containing its Cloud namespace
  connection settings.
- A service restart resets the mode to Monitoring and first drives all pins
  high/off. Graceful shutdown drives them off again.

## Relay contract

| Color | Channel | BCM GPIO | Active level |
| --- | ---: | ---: | --- |
| Green | CH1 | 26 | Low |
| Yellow | CH2 | 20 | Low |
| Red | CH3 | 21 | Low |

- Colors are independent and GPIO readback is the source of truth.
- Normal commands use one complete-state `set_lights` Standalone Activity on
  task queue `traffic-light-gpio`, at most one at a time. Absolute writes
  make retries idempotent.
- A shared Pi authority serializes local GPIO access and rejects Activities
  from an old mode epoch. Local writes are reserved for startup, shutdown,
  clearing Manual mode before monitoring, and Cloud failure fallback.

## Monitoring contract

- Poll Temporal every five seconds across the configured namespace. Query all
  Running Workflows and terminal runs closed in the last 60 seconds; inspect
  each running Workflow's pending Activity and Workflow Task attempts and the
  first event of retry-chain runs.
- Green: at least one Running Workflow with no active retry, or a Workflow
  Completed in the last 60 seconds. A normal timer or signal wait is healthy.
- Yellow: at least one active Activity, Workflow Task, or Workflow Execution
  retry. Yellow clears when the retry recovers.
- Red: at least one Failed, Timed Out, Canceled, or Terminated Workflow run in
  the last 60 seconds, or a pending Activity/Workflow Task with three failed
  attempts. A failed Workflow attempt lights red during its next retry, but a
  later successful run in the same chain clears that red immediately.
- Multiple colors can be on together. With no matching Workflows, all are off.
- Recent terminal results expire after 60 seconds. Clear records a local
  acknowledgement cutoff on disk that survives Pi restart; it does not alter
  Temporal or clear an active retry.
- After three failed Cloud polls, show red only through local GPIO and expose
  the error in the UI. The next successful poll restores observed status.
- Only dispatch a new state when it differs from Pi-confirmed GPIO.

## Manual and web contract

- Switching to Manual mode turns all lights off. Manual toggles set a complete
  state and wait for Pi readback. They use Standalone Activities while Cloud is
  available and local GPIO fallback while it is unavailable.
- Starting Monitoring polls immediately. A Pi restart always returns to
  Monitoring even if Manual mode was selected before restart.
- Disable manual toggles while Monitoring or while a command is pending.
- Show category counts, last successful poll, errors, confirmed GPIO, and
  links to Workflow runs that drive yellow or red. Show the configured Temporal
  namespace name beside the monitor heading in both modes.
- UI commands and polls are serialized. Delayed Activities from an older mode
  or local fallback cannot overwrite current GPIO state.

## Safety and verification

- Tests use fake GPIO and Temporal clients; no tests energize relays.
- Production GPIO writes use `pinctrl` and a narrow sudoers rule.
- The Pi and Cloud have been checked with controlled healthy, completed,
  Activity-retry, whole-Workflow-retry, and failed runs. Workflow Task retrying
  lit yellow, but its three-failure red threshold, the exact 60-second expiry,
  and the expected concurrency ceiling have not been verified live.

const LIGHTS = ["red", "yellow", "green"]

const lightsElement = document.querySelector("#lights")
const refreshButton = document.querySelector("#refresh")
const listenToggleButton = document.querySelector("#listen-toggle")
const clearTerminalButton = document.querySelector("#clear-terminal")
const modeLabel = document.querySelector("#mode-label")
const namespaceName = document.querySelector("#namespace-name")
const lastPollElement = document.querySelector("#last-poll")
const statusElement = document.querySelector("#status")
const statusDot = document.querySelector("#status-dot")

let confirmedStates = Object.fromEntries(LIGHTS.map((color) => [color, false]))
let commandPending = true
let listening = false

function createLightControl(color) {
  const control = document.createElement("article")
  control.className = "light-control"
  control.dataset.color = color
  control.innerHTML = `
    <div class="lamp-housing" aria-hidden="true"><div class="lamp"></div></div>
    <div class="light-copy">
      <h2>${color}</h2>
      <p class="light-state">Off</p>
    </div>
    <button class="light-button" type="button" data-action="toggle">Turn on</button>
  `
  return control
}

function renderControls() {
  for (const color of LIGHTS) {
    const control = createLightControl(color)
    lightsElement.append(control)
  }
  applyConfirmedStates()
}

function applyConfirmedStates() {
  for (const color of LIGHTS) {
    const control = lightsElement.querySelector(`[data-color="${color}"]`)
    const isOn = confirmedStates[color]
    control.classList.toggle("is-on", isOn)
    control.querySelector(".light-state").textContent = isOn ? "On — confirmed" : "Off — confirmed"
    control.querySelector("button").textContent = commandPending
      ? "Please wait…"
      : isOn
        ? "Turn off"
        : "Turn on"
    control.querySelector("button").disabled = commandPending || listening
  }
  refreshButton.disabled = commandPending
  listenToggleButton.disabled = commandPending
  clearTerminalButton.disabled = commandPending || !listening
  listenToggleButton.textContent = listening ? "Switch to manual" : "Start monitoring"
  modeLabel.textContent = listening ? "Monitoring mode" : "Manual mode"
  document.body.classList.toggle("is-listening", listening)
}

function setStatus(message, mode) {
  statusElement.textContent = message
  statusElement.parentElement.hidden = !message
  statusDot.className = "status-dot"
  if (mode) statusDot.classList.add(`is-${mode}`)
}

async function requestJson(path, options = {}) {
  const response = await fetch(path, options)
  if (!response.ok) {
    throw new Error(`Request failed (${response.status})`)
  }
  return response.json()
}

async function refreshState() {
  commandPending = true
  applyConfirmedStates()
  setStatus("Reading live GPIO state…")
  try {
    confirmedStates = await requestJson("/api/lights")
    setStatus("Pi state confirmed", "ready")
  } catch (error) {
    setStatus(`Could not read GPIO: ${error.message}`, "error")
  } finally {
    commandPending = false
    applyConfirmedStates()
  }
}

function renderWorkflowList(elementId, workflows) {
  const list = document.querySelector(elementId)
  list.parentElement.hidden = workflows.length === 0
  list.replaceChildren()
  for (const workflow of workflows) {
    const item = document.createElement("li")
    const link = document.createElement("a")
    link.href = workflow.url
    link.target = "_blank"
    link.rel = "noopener noreferrer"
    link.textContent = workflow.workflow_id
    item.append(link, document.createTextNode(` — ${workflow.reason}`))
    list.append(item)
  }
}

function displayListenerStatus(listenerStatus) {
  listening = listenerStatus.listening
  namespaceName.textContent = listenerStatus.namespace
  confirmedStates = listenerStatus.confirmed_states
  document.querySelector("#healthy-count").textContent = listenerStatus.counts.healthy
  document.querySelector("#retrying-count").textContent = listenerStatus.counts.retrying
  document.querySelector("#completed-count").textContent = listenerStatus.counts.completed
  document.querySelector("#failed-count").textContent = listenerStatus.counts.failed
  renderWorkflowList("#retrying-workflows", listenerStatus.retrying_workflows)
  renderWorkflowList("#error-workflows", listenerStatus.error_workflows)
  document.querySelector(".workflow-details").hidden =
    !listening ||
    (listenerStatus.retrying_workflows.length === 0 && listenerStatus.error_workflows.length === 0)
  if (listening && listenerStatus.last_success_at) {
    const lastPoll = new Date(listenerStatus.last_success_at)
    lastPollElement.textContent = `Last successful poll ${lastPoll.toLocaleTimeString()}`
  } else if (listening) {
    lastPollElement.textContent = "Waiting for first successful poll"
  }
  if (listenerStatus.error) {
    setStatus(`Connection error: ${listenerStatus.error}`, "error")
  } else {
    setStatus("")
  }
  applyConfirmedStates()
}

async function refreshListenerStatus() {
  if (commandPending) return
  try {
    displayListenerStatus(await requestJson("/api/listener"))
  } catch (error) {
    setStatus(`Could not read monitor: ${error.message}`, "error")
  }
}

async function toggleListening() {
  commandPending = true
  applyConfirmedStates()
  setStatus(listening ? "Switching to manual and turning all lights off…" : "Starting monitor…")
  try {
    const endpoint = listening ? "/api/listener/stop" : "/api/listener/start"
    displayListenerStatus(await requestJson(endpoint, { method: "POST" }))
  } catch (error) {
    setStatus(`Mode change failed: ${error.message}`, "error")
  } finally {
    commandPending = false
    applyConfirmedStates()
  }
}

async function clearTerminalStates() {
  commandPending = true
  applyConfirmedStates()
  setStatus("Clearing recent completed and failed Workflow states…")
  try {
    displayListenerStatus(
      await requestJson("/api/listener/clear", { method: "POST" }),
    )
  } catch (error) {
    setStatus(`Clear failed: ${error.message}`, "error")
  } finally {
    commandPending = false
    applyConfirmedStates()
  }
}

async function setLight(color) {
  commandPending = true
  applyConfirmedStates()
  const targetState = !confirmedStates[color]
  setStatus(`Changing ${color}…`)
  try {
    const desiredStates = { ...confirmedStates, [color]: targetState }
    confirmedStates = await requestJson("/api/lights", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(desiredStates),
    })
    setStatus(`${color[0].toUpperCase()}${color.slice(1)} state confirmed`, "ready")
  } catch (error) {
    setStatus(`Change failed: ${error.message}`, "error")
  } finally {
    commandPending = false
    applyConfirmedStates()
  }
}

lightsElement.addEventListener("click", (event) => {
  const button = event.target.closest("[data-action='toggle']")
  if (!button || commandPending) return
  const control = button.closest("[data-color]")
  void setLight(control.dataset.color)
})

refreshButton.addEventListener("click", () => {
  if (!commandPending) void refreshState()
})

listenToggleButton.addEventListener("click", () => {
  if (!commandPending) void toggleListening()
})

clearTerminalButton.addEventListener("click", () => {
  if (!commandPending && listening) void clearTerminalStates()
})

renderControls()
void (async () => {
  try {
    displayListenerStatus(await requestJson("/api/listener"))
    if (!listening) await refreshState()
  } catch (error) {
    setStatus(`Could not initialize controls: ${error.message}`, "error")
  } finally {
    commandPending = false
    applyConfirmedStates()
  }
})()
window.setInterval(() => void refreshListenerStatus(), 5000)

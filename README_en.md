<div align="center">
<img src="logo.png" alt="Model Status" width="160" />
<h1>Model Status</h1>
<p><strong>Check every model provider AstrBot uses with one click, catch connectivity problems early, and get notified when a provider starts failing.</strong></p>
<p><sub>Connectivity checks &nbsp;&nbsp; Continuous monitoring &nbsp;&nbsp; Failure alerts &nbsp;&nbsp; Image reports</sub></p>
<p><a href="README.md">中文</a> &nbsp;/&nbsp; <strong>English</strong></p>
</div>

## Features

- **WebUI dashboard**: the "Model Connectivity" page inside the plugin details groups every loaded model provider by adapter and shows it as a card. One click tests all providers in parallel, with status, latency and error details refreshing live.
- **Disable a failing provider in place**: disable it right from the card, no detour to the config page.
- **Continuous monitoring**: once enabled, the plugin tests every provider on your chosen interval (1–1440 minutes, 5 minutes by default) and records each result. The status page shows overall health, 24h / 7d uptime, 7-day average latency and a 7-day timeline (one segment per 4 hours, shaded by that segment's average latency). Search by name, adapter or model, filter by status, and click a timeline segment to see every check inside it.
- **Failure alerts**: when a provider fails enough times in a row, the plugin notifies the AstrBot admins or your own targets. Per-provider and global cooldowns, quiet hours with delayed delivery, and recovery notices are supported.
- **Chat command `/模型状态`** (aliases `/ms`, `/modelstatus`): run a check from any chat and get the report as an image.
- **Every provider type is covered**: chat completion, speech-to-text, text-to-speech, embedding and rerank providers. Checks are read-only — they never write to your conversation history and never disturb normal chats.

### Model connectivity page (Tab 1)

1. Open the "Plugins" page in the AstrBot WebUI and click this plugin's card.
2. The "Model Connectivity" page opens first; models configured under the same adapter are grouped into one card.
3. Click "Test all", or "Test" on a single model's row.
4. Badge meanings: grey "Not tested" means not tested yet or the run was interrupted; blue "Testing" means a request is in flight; green "OK" means the provider works and shows the latency in milliseconds; red "Failed" means it does not, and expanding it reveals the error summary.
5. Each provider card shows the total number of checks and the last 7 days of history.

### Continuous monitoring page (Tab 2)

1. Switch to the "Continuous Monitoring" tab, turn on "Enable continuous monitoring", then set the interval and the per-check timeout.
2. Settings take effect as soon as they are saved: the plugin tests every loaded provider on that interval and appends the results to the history file (`data/plugin_data/astrbot_plugin_model_status/history.json`).
3. "Test now" runs a round immediately and records it the same way.
4. Each provider keeps up to 2000 records by default (adjustable); older records are trimmed automatically.
5. The page reads like a status page: an overall banner on top (all systems operational / some components failing / not started yet), then per component its current status, 24h and 7d uptime, 7-day average latency, last check time and the 7-day timeline (green = all checks passed, red = failures, grey = no data, brightness follows that segment's average latency).
6. Search by provider name, adapter or model, filter by status (OK / failed / not tested), and click a timeline segment to inspect the checks inside it.

### Failure alerts

1. In the "Failure alerts" area of the "Continuous Monitoring" page, turn the alerts on.
2. Set the threshold: how many consecutive failures trigger a notification (1 by default).
3. Set the cooldowns: the per-provider cooldown is the minimum gap between two alerts for the same provider (360 minutes by default); the global cooldown silences all other alerts for a while after any alert (30 minutes by default).
4. Optionally enable quiet hours (DND) with a start and end time (overnight ranges such as 22:00–08:00 work): alerts raised during that window are delayed until it ends.
5. A recovery notice is sent when the provider works again.

## Commands

| Command | Permission | Description |
|---------|------------|-------------|
| `/模型状态` | Everyone | Test every model provider and return a report (an image, falling back to plain text when rendering fails) |
| `/ms`, `/modelstatus` | Everyone | Aliases of `/模型状态` with identical behaviour |

## Configuration

Adjust these on the "Configuration" tab of the plugin details page:

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| Render mode (`render_mode`) | string | `pillow` | How the `/模型状态` report is produced: `pillow` draws it in-process, `playwright` takes a browser screenshot (install Playwright and Chromium yourself), `text` returns plain text |
| Notify admins (`notify_admins`) | bool | `true` | Notify the admins configured in AstrBot when a provider keeps failing |
| Custom targets (`notify_targets`) | list | empty | Extra group or private chats that also receive alerts, alongside the admin notice |

Each custom target needs three fields:

- **Platform**: for example `aiocqhttp` (QQ), `qbot`, `webchat`
- **Message type**: `FriendMessage` (private chat) or `GroupMessage` (group chat)
- **Session ID**: the QQ number for a private chat, the group number for a group chat

The monitoring interval, timeout, alert threshold and cooldowns, and quiet hours all live on the "Continuous Monitoring" page and apply immediately — no config file editing needed.

## FAQ

- **The plugin will not load / the market says the AstrBot version is unsupported**: the plugin page uses the newer view directory, so it needs AstrBot **4.29.0 or newer**; on older versions upgrade AstrBot or stay on v1.2.1.
- **The page says no model providers are loaded**: add and **enable** providers on the "Model Providers" page in the WebUI, then reload the plugin or refresh the page.
- **Checks time out**: manual checks allow 45 seconds and continuous checks 30 seconds by default; on a slow network raise the timeout to between 5 and 300 seconds on the "Continuous Monitoring" page.
- **Error text is truncated**: error details keep up to 500 characters; the full log is in the AstrBot console.
- **Continuous monitoring does nothing**: make sure "Enable continuous monitoring" is on. Its state is stored in the plugin data directory, so it survives a reload.
- **History uses disk space**: 2000 records per provider by default, a few tens of KB.
- **No alert arrived**: check that alerts are enabled, that you are not inside the global cooldown or quiet hours, and that the targets in the plugin configuration are correct.
- **`/模型状态` returns plain text instead of an image**: both Pillow and Playwright failed to render, so the plugin fell back to text; the console log says why.

## Related plugins

- [astrbot_plugin_llm_balance](https://github.com/XTsat/astrbot_plugin_llm_balance): check the remaining balance of AstrBot model providers in bulk
- [astrbot_plugin_model_manager](https://github.com/NoFizz/astrbot_plugin_model_manager): manage the model configuration other AstrBot plugins use, in bulk

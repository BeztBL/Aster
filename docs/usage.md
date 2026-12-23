[Aster](../README.md) · [简体中文](usage.zh-CN.md) · [Installation and troubleshooting](installation.md)

# Using Aster

## Find your first usage records

Aster reads records on your computer. **You can view usage without adding an account or signing in to Codex.** If you just started using a tool, run a task locally and refresh the dashboard.

1. Pick a platform and time range in the compact window. **Open full dashboard** keeps your platform, account and time range.
2. Check **Overview** for trends and model rankings. To investigate a spike, narrow the time range with **Custom** and open **Activity** to inspect models, conversations or Codex accounts.
3. Check the attribution details to see why a Codex event was assigned to an account. In the compact window, **Usage details** shows how many tokens relied on inference.

| Source | How to add records |
| --- | --- |
| Codex, Claude Code, Gemini CLI, Antigravity and DeepSeek Harness | Aster reads local logs automatically. For custom directories, check [search paths and environment variables](architecture.md). |
| xAI | Select **xAI → Import CSV** in the compact window or **Preferences → System → Import xAI CSV** in the full dashboard. Choose a Unified Billing CSV exported from xAI. |

Intraday charts and the last five minutes include only events with a known time. Records with just a date still count toward daily totals. If records are missing, check the time range, platform and account filters or see [troubleshooting](installation.md).

## Compare subscriptions with API pricing

In the full dashboard, open **Preferences → Subscriptions** and check the monthly fee for each platform in USD. The billing month is independent of the overview time range. The default fee applies to every month. If you changed plans or received a discount, enter the amount for that month. Clear the override to use the default again, or enter 0 to turn off the comparison for that month.

**What does 150% payoff mean?** If you pay $20 a month and the same usage would cost an estimated $30 at API rates, the dashboard shows $30 ÷ $20 = 150%. This ratio compares two ways of pricing the same usage. Check your provider’s bill for actual charges.

- For Codex, only usage attributed to subscription accounts counts, including matches inferred from local records. Custom API and unattributed usage are excluded. This can make the subscription estimate lower than the overview total.
- Aster uses locally saved price history and may use fallback prices for some models. Unpriced xAI records count toward token totals. Only priced records contribute to dollar totals. See [pricing and metrics](architecture.md).

## View history and switch accounts

**Selecting an account in the usage list only filters records.** The current selection shows your active configuration. **Last logged** shows the source of the most recent timed usage event. These can differ just after a switch, before the new account records any usage.

### Add an account

Open **Codex → Manage accounts → Add account** at the top of either dashboard. Account management is available in Aster. The dashboard-only AI Usage Hub build omits it.

- **Subscription accounts** support browser sign-in. Sign-in and quota refresh require the Codex CLI. On Windows and Linux, **Save current login** can import a readable file-based login. The Mac app supports migration from Codex Account Switcher under its [MIT license](../Sources/Accounts/LICENSE.txt).
- **Custom API** requires a Responses API compatible base URL and key. Name and model are optional. Choose a trusted HTTPS endpoint. HTTP is allowed only on loopback. Changing the endpoint requires you to enter the key again.

### Switch safely

1. Finish or stop active tasks. On Windows and Linux, close the clients using the same Codex home directory.
2. Open the Codex account menu, check remaining quotas and choose **Switch** next to the target. Verify the account or API address in the confirmation dialog. Codex can send your key and request contents to the selected provider.
3. Confirm the switch. On macOS, Aster coordinates a Codex Desktop restart. On Windows and Linux, reopen your clients manually. Verify the active account before starting a new task.

To return to your earlier settings on Windows and Linux, close the clients and select **Manage accounts → Restore original settings**. Restore them before moving your Codex home or removing Aster data.

## Customize the compact window

Open **Preferences → Popover** to select visible platforms and sections, set the start date for totals or adjust transparency from 0% to 100% (default 92%). macOS uses native background blur. Windows and Linux use an in-app background. Hidden platforms still count toward the all-platform total.

## Share screenshots or export a ledger

Before launch, set `"privacyMode": true` in `pricing.json` in the data directory or set `AI_USAGE_HUB_PRIVACY=1`. This hides account aliases, suffixes and conversation titles on the dashboard and in new HTML reports. Earlier exports and the local ledger keep their original contents.

Select **Full ledger** in the sidebar of the full dashboard to generate an HTML report. macOS opens the generated file. On Windows and Linux, the report opens in a new tab or downloads. Check its contents before sharing.

**Close the account editor and switch confirmation before taking screenshots.** Both can still show account or endpoint details. Credentials and recovery copies are stored locally. Keep account files, raw logs and backups private. Aster fetches public prices by default. `AI_USAGE_HUB_OFFLINE=1` disables price downloads only. Sign-in and quota refresh can still connect to account services. See [security and storage](../SECURITY.md).

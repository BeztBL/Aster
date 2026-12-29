[Aster](../README.md) · [简体中文](usage.zh-CN.md) · [Installation and troubleshooting](installation.md)

# Using Aster

## Find your first usage records

**You can view usage without adding an account or signing in to Codex.** Aster reads local records. If you just started using a tool, run a task on this computer and refresh the dashboard.

Choose **Open full dashboard** in the compact window to keep your platform, account and time range. **If the dashboard is empty**, select **All platforms** and **All time** and clear any account or model filters. If records are still missing, check the sources below or see [troubleshooting](installation.md#troubleshooting).

### How do I investigate a spike?

This example uses sample data to find the busiest day of the week for Codex and see which tasks drove the spike.

![Aster example with markers on Codex (1), 7 days (2), the December 12 peak of 850K tokens (3) and Custom (4).](images/usage.png)

1. Under **Platforms**, select **Codex**. Leave **Accounts & APIs** and **All models** selected.
2. Choose **7 days** in the top right. The weekly total is **2.5 million tokens**.
3. Read the daily **Usage trend**. The peak is **850,000 tokens on December 12**. The model rankings below still cover the whole week.
4. Choose **Custom** and set both dates to December 12. Click a model in the updated rankings to open **Activity**. Expand a row to see the token breakdown. Click the conversation ID to see other records from that conversation.

Here, the top model for December 12 is `gpt-5.2`. Its 09:00 conversation used 510,000 tokens, or 60% of that day's total.

### Where records come from

| Source | How to add records |
| --- | --- |
| Codex, Claude Code, Gemini CLI, Antigravity and DeepSeek Harness | Aster reads local logs automatically. For custom directories, check [search paths and environment variables](architecture.md). |
| xAI | Select **xAI → Import CSV** in the compact window or **Preferences → System → Import xAI CSV** in the full dashboard. Choose a Unified Billing CSV exported from xAI. |

Intraday charts and the last five minutes include only events with a known time. Records with just a date still count toward daily totals.

## Compare subscriptions with API pricing

In the full dashboard, open **Preferences → Subscriptions** and check the monthly fee for each platform in USD. The billing month is independent of the overview time range. The default fee applies to every month. If you changed plans or received a discount, enter the amount for that month. Clear the override to use the default again, or enter 0 to turn off the comparison for that month.

**What does 150% payoff mean?** If you pay $20 a month and the same usage would cost an estimated $30 at API rates, the dashboard shows $30 ÷ $20 = 150%. This ratio compares two ways of pricing the same usage. Check your provider’s bill for actual charges.

- For Codex, only usage attributed to subscription accounts counts, including matches inferred from local records. Custom API and unattributed usage are excluded. This can make the subscription estimate lower than the overview total.
- Aster uses locally saved price history and may use fallback prices for some models. Unpriced xAI records count toward token totals. Only priced records contribute to dollar totals. See [pricing and metrics](architecture.md).

## View history and switch accounts

**Selecting an account in the usage list only filters records.** The current selection shows your active configuration. **Last logged** shows the source of the most recent timed usage event. These can differ just after a switch, before the new account records any usage.

Check **Activity** for the evidence behind each event. In the compact window, **Usage details** shows how many tokens relied on inference.

### Add an account

Open **Codex → Manage accounts → Add account** at the top of either dashboard. Account management is available in Aster. The dashboard-only AI Usage Hub build omits it.

- **Subscription accounts** support browser sign-in. Sign-in and quota refresh require the Codex CLI. On Windows and Linux, **Save current login** can import a readable file-based login. The Mac app supports migration from Codex Account Switcher under its [MIT license](../Sources/Accounts/LICENSE.txt).
- **Custom API** requires a Responses API compatible base URL and key. Name and model are optional. Choose a trusted HTTPS endpoint. HTTP is allowed only on loopback. Changing the endpoint requires you to enter the key again.

### Check remaining quota

Opening the dashboard checks the current subscription’s five-hour and weekly limits. Open the account picker or management list to check all subscriptions independently. Custom API profiles are excluded. Select **Refresh quotas** in the picker to retry.

The timestamp shows the last successful read. If one account shows **Failed**, the others can still update. Once a reset time passes, that window shows a dash until it refreshes. The other window remains visible if still valid. Checking quotas leaves your active account and reset credits unchanged.

All three platforms check about every 25 seconds while the dashboard is visible. Reopening within five seconds reuses the previous request. On Windows and Linux, hidden dashboards pause polling and check again when you return. The Mac menu bar checks the current subscription about every 50 seconds in the background. Overlapping reads are combined and provider usage may lag.

### Switch safely

1. Finish or stop active tasks. On Windows and Linux, close the clients using the same Codex home directory.
2. Open the Codex account menu, check remaining quotas and choose **Switch** next to the target. Verify the account or API address in the confirmation dialog. Codex can send your key and request contents to the selected provider.
3. Confirm the switch. On macOS, Aster coordinates a Codex Desktop restart. On Windows and Linux, reopen your clients manually. Verify the active account before starting a new task.

If Codex signs you out, choose another saved account or API and confirm. An expired subscription still requires renewal. If someone signs in to a different account while you are reviewing the switch, reopen the menu and check the current account. On macOS, reopen **Manage accounts** to bring a pending confirmation to the front in full screen.

To return to your earlier settings on Windows and Linux, close the clients and select **Manage accounts → Restore original settings**. Restore them before moving your Codex home or removing Aster data.

See the [account switching checks](account-checks.md) for cancellation, failed writes and usage split across accounts.

## Customize the compact window

Open **Preferences → Popover** to select visible platforms and sections, set the start date for totals or adjust transparency from 0% to 100% (default 92%). macOS uses native background blur. Windows and Linux use an in-app background. Hidden platforms still count toward the all-platform total.

## Share screenshots or export a ledger

Before launch, set `"privacyMode": true` in `pricing.json` in the data directory or set `AI_USAGE_HUB_PRIVACY=1`. This hides account aliases, suffixes and conversation titles on the dashboard and in new HTML reports. Earlier exports and the local ledger keep their original contents.

Select **Full ledger** in the sidebar of the full dashboard to generate an HTML report. macOS opens the generated file. On Windows and Linux, the report opens in a new tab or downloads. Check its contents before sharing.

**Close the account editor and switch confirmation before taking screenshots.** Both can still show account or endpoint details. Credentials and recovery copies are stored locally. Keep account files, raw logs and backups private. Aster fetches public prices by default. `AI_USAGE_HUB_OFFLINE=1` disables price downloads only. Sign-in and quota refresh can still connect to account services. See [security and storage](../SECURITY.md).

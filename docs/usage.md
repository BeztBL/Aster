[Aster](../README.md) · [简体中文](usage.zh-CN.md) · [Installation and troubleshooting](installation.md)

# Using Aster

## Find your first usage records

**You can view usage without adding an account or signing in to Codex.** Aster reads local records. If you just started using a tool, run a task on this computer and refresh the dashboard.

Choose **Open full dashboard** in the compact window to keep your platform, account and time range. **If the dashboard is empty**, select **All platforms** and **All time** and clear any account or model filters. If records are still missing, check the sources below or see [troubleshooting](installation.md#troubleshooting).

### How do I start Aster at sign-in and show the Windows widget?

Open **Preferences → Popover** or the small panel’s gear menu. Both switches are off by default.

- **Start at sign-in** launches the tray service when you sign in to Windows. It leaves the main dashboard closed.
- **Floating window** pins today’s tokens across all platforms and the active subscription’s remaining 5h quota above other windows. Drag to move or click to open the dashboard. Expired or unavailable quota shows a dash. The widget requires Python’s Tcl/Tk component.

Turn on both to restore the widget and its position at sign-in. Closing the widget keeps the tray service running. Right-click the tray icon to show the widget again.

### Where can I find updates?

Open **Preferences → System → Updates** to check manually, read release notes or turn off automatic checks. While running, supported Aster versions check GitHub for stable releases about every six hours by default. Both dashboards show a notice when an update is available. Windows also requests a tray notification. **Skip release** silences automatic notices for that version only.

**Download on GitHub** opens the matching release page. Aster never installs software or restarts itself for an update. Users of the 2.0.1 release and earlier need to upgrade manually once to receive future notices.

### How much did one session or a group of sessions use?

Choose **Sessions** in the full dashboard and set a time range. For the entire history of a session, choose **All time** and clear the account and model filters. Switching accounts or models within a session does not split it.

**A Codex session includes its subagents at every depth by default.** Expand the main session to compare its own usage with each branch. Expand a subagent to see any agents it called. Check a branch for its total or the separate self row for direct usage alone.

For example, if a main session uses 1,000 tokens, a subagent uses 400 and its own child uses 100, the main total is 1,500 and the subagent branch totals 500. Checking both rows still gives 1,500. Aster applies time, model and account filters to individual records before totaling branches.

Refresh usage after upgrading. Aster links older sessions using local Codex logs and database records. Matching subagents remain visible even if the main session has no usage in the current filters. Sessions without evidence of a parent stay separate. Keep your existing ledger.

- Search by name, panel ID, model or account, or paste a Codex thread link. Names come from the local Codex `session_index.jsonl` index. A subagent without a title can display its local nickname and short task name. In privacy mode or without a name, use the platform, anonymous ID and activity time to identify a session.
- Check one row for its totals or several to combine them. **Select all** adds matches across all pages. Click **Deselect all** in the same spot to remove matches and keep your other selections. Searches preserve earlier selections. Use **Selected only** to review them, or **Clear selection** to see totals for all matches again.
- The summary shows tokens, input, cache reads and writes, output, steps and estimated API value within the current filters. Choose **View activity** to inspect individual records, or **Overview** for trends across the selected sessions.

Unpriced steps contribute tokens only. Records without session IDs, including xAI billing imports and Codex profile top-ups, appear separately and are excluded from session totals.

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

### Remove an account or API profile

Open **Codex → Manage accounts** and select the trash button on the profile. Check the name and the changes before confirming. You can also remove the current account, the last remaining profile or an account that needs a new sign-in.

- **Subscription**　Aster removes its local copy of the login. Your Codex sign-in, subscription and usage history stay intact. To add it again, save the current login or sign in from **Add account**.
- **API profile**　Removal deletes the profile and key saved by Aster on this device. For an active API, confirmation also restores the previous Codex settings. Save your work and follow any restart prompt. If Aster detects conflicting changes, review them before retrying. You can revoke the key separately with your provider.

### Check remaining quota

The badge beside the account name reflects the plan reported by the service. Aster displays `prolite` as **Pro100** and `pro` as **Pro**. Unrecognized plans may show **Plan**. Privacy mode hides plan names. A badge never changes your monthly fee settings.

Opening the dashboard checks the current subscription’s five-hour and weekly limits. Open the account picker or management list to check all subscriptions independently. Custom API profiles are excluded. Select **Refresh quotas** in the picker to retry.

The timestamp shows the last successful read. If one account shows **Failed**, the others can still update. Once a reset time passes, that window shows a dash until it refreshes. The other window remains visible if still valid. Checking quotas leaves your active account and reset credits unchanged.

All three platforms check about every 25 seconds while the dashboard is visible. Reopening within five seconds reuses the previous request. On Windows and Linux, hidden dashboards pause polling and check again when you return. The Mac menu bar checks the current subscription about every 50 seconds in the background. Overlapping reads are combined and provider usage may lag.

### Switch safely

1. Finish or stop active tasks. Close other clients sharing the Codex home. If the confirmation button does not offer a restart, quit the desktop app too.
2. Open the Codex account menu, check remaining quotas and choose **Switch** next to the target. Verify the account or API address in the confirmation dialog. Codex can send your key and request contents to the selected provider.
3. Confirm the switch. On macOS, Aster coordinates a Codex Desktop restart. On Windows, **Switch and restart** attempts to reopen the supported desktop app. Otherwise, including on Linux, reopen clients manually. Verify the active account before starting a new task.

If Codex signs you out, choose another saved account or API and confirm. An expired subscription still requires renewal. If someone signs in to a different account while you are reviewing the switch, reopen the menu and check the current account. On macOS, reopen **Manage accounts** to bring a pending confirmation to the front in full screen.

To return to your earlier settings on Windows and Linux, close the clients and select **Manage accounts → Restore original settings**. Restore them before moving your Codex home or removing Aster data.

See the [account switching checks](account-checks.md) for cancellation, failed writes and usage split across accounts.

### Troubleshoot a 401 or a quota timeout

**Sign in again** means Aster has paused requests with a rejected login. It hides the old percentages and blocks switching to that profile. Other subscriptions continue to refresh. Relaunching Aster checks the login again.

1. Open **Manage accounts**, select **Sign in again** for the affected profile and choose the same account in your browser. If it is the active account on macOS, sign in through Codex first, then choose **Add account → Register Current Account**.
2. Check the plan and last update time. Aster preserves the saved profile’s note and position. On Windows and Linux, choose **Switch** if prompted to activate the new sign-in.
3. If the service reports only a weekly quota, the five-hour field shows a dash. A network timeout preserves the last successful timestamp. Wait for the next automatic check or select **Refresh quotas**.

- **Only older chats fail.** Start a new chat and check its provider. Existing conversations can retain their original provider. Aster leaves conversation history untouched.
- **New chats fail too.** Verify the selected account, endpoint and sign-in or API key. A configuration conflict can mean another client changed the provider, model or key. Keep your recovery copy.
- **Quota checks time out.** Check the Codex CLI and network connection. On Windows and Linux the isolated sign-in and quota processes honor an explicit `respect_system_proxy` preference. A slow plan lookup can time out without discarding a valid quota reading.

## Customize the compact window

Open **Preferences → Popover** to select visible platforms and sections, set the start date for totals or adjust transparency from 0% to 100% (default 92%). macOS uses native background blur. Windows and Linux use an in-app background. Hidden platforms still count toward the all-platform total.

## Share screenshots or export a ledger

Before launch, set `"privacyMode": true` in `pricing.json` in the data directory or set `AI_USAGE_HUB_PRIVACY=1`. This hides account aliases, suffixes and conversation titles on the dashboard and in new HTML reports. Earlier exports and the local ledger keep their original contents.

Select **Full ledger** in the sidebar of the full dashboard to generate an HTML report. macOS opens the generated file. On Windows and Linux, the report opens in a new tab or downloads. Check its contents before sharing.

**Close the account editor and switch confirmation before taking screenshots.** Both can still show account or endpoint details. Credentials and recovery copies are stored locally. Keep account files, raw logs and backups private. Aster checks public prices and stable releases by default. `AI_USAGE_HUB_OFFLINE=1` disables price downloads and release checks. Sign-in and quota refresh can still connect to account services. See [security and storage](../SECURITY.md).

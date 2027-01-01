<p align="center">
  <img src="assets/icon.svg" width="128" height="128" alt="starstrata">
</p>

<h1 align="center">starstrata</h1>

<p align="center">English | <a href="README.zh-TW.md">繁體中文</a></p>

<p align="center">
  <a href="https://github.com/xjin9612/starstrata/actions/workflows/ci.yml"><img src="https://github.com/xjin9612/starstrata/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
</p>

starstrata collects GitHub trends every day and keeps them as a long-term history, so you can see what is rising, what is new, and which repos are suddenly taking off.

**Live dashboard: <https://xjin9612.github.io/starstrata/>** (interface in Traditional Chinese)

- **Daily snapshots**: GitHub Trending (overall plus six languages; daily, weekly and monthly), recently created repos that reached the star threshold, and star counts of every tracked repo.
- **Dashboard**: trending cards, new entries, daily gainers, breakout alerts, streak history, weekly and monthly reports, and the star history of every repo. Filter by language and topic, or search for a repo.
- **Telegram**: a daily summary, breakout alerts and streak notices. Weekly and monthly reports include AI summaries.
- **Languages**: the interface, messages and reports are in Traditional Chinese or English, and repo descriptions are translated into the language set in `translation.target`.
- Runs entirely on GitHub Actions: no server and no database host.

![Trending page](docs/screenshots/trending.png)

## Before you start

- **Cost**: standard GitHub-hosted runners are free in public repositories ([GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)). Keep your fork public.
- **API rate limit**: `GH_PAT` shares the 5,000 requests per hour limit with every other personal access token of your account ([rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)). One run uses up to about 1,000 REST requests, set by `backfill.daily_request_budget`, plus a few others.
- **Gemini free tier**: Google uses content sent through unpaid services to improve its products, and human reviewers may read it ([Gemini API terms](https://aistudio.google.com/docs/terms)). starstrata only sends public repo descriptions and READMEs.

## Deploy your own

1. Fork this repo and keep it public. If the Actions tab asks you to enable workflows, enable them.
2. Edit `config.toml`, and empty `notes.toml` (it holds the original author's personal notes):
   - Set `notify.site_url` to `https://<your-user>.github.io/<repo>/`. With `""`, Telegram messages have no dashboard button, and the share preview tags have no URL or image.
   - Set `i18n.locale` to `zh-TW` or `en` for the dashboard, Telegram messages and reports.
   - Set `translation.target` to the language for repo descriptions (for example `ja`); `""` turns translation off.
   - `starcore.url` and `starfault.url` are the sibling sites in the footer; set them to `""` if you don't want them.
3. Create repository secrets in Settings → Secrets and variables → Actions:

   | Name | Required | Purpose |
   |---|---|---|
   | `GH_PAT` | Yes | Fine-grained personal access token with no extra permissions; it can read public repos ([docs](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)) |
   | `TELEGRAM_BOT_TOKEN` | No | Telegram bot token; without it no messages are sent |
   | `TELEGRAM_CHAT_ID` | No | Chat that receives the messages; see [Telegram](#telegram) |
   | `GEMINI_API_KEY` | No | Description translation and report summaries (default provider). Create one for free in [Google AI Studio](https://aistudio.google.com). Without it, original descriptions are shown and reports have no summaries |
   | `ANTHROPIC_API_KEY` | No | Used instead of Gemini when `reports.provider` is `anthropic` |

   To send to one topic of a group, also create the repository variable `TELEGRAM_THREAD_ID` on the Variables tab of the same page; see [Telegram](#telegram).

4. In Settings → Pages → Build and deployment, set Source to **GitHub Actions**.
5. Run the first collection in Actions → `Daily` → Run workflow, or with `gh workflow run daily.yml -R <owner>/<repo>`.

After that, `Daily` runs every day at 21:17 UTC (05:17 in `Asia/Taipei`) with a backup run at 03:47 UTC, which is skipped when the day's data is already complete. GitHub delays or drops scheduled runs under load. Each collection run commits snapshots and reports to the repo, updates the SQLite database in the release tagged `db`, sends the Telegram messages and deploys the dashboard.

The first day only sets the baseline. New entries, daily gainers and breakout alerts appear from the second day.

Pushing to `main` does not redeploy the dashboard. You can start a run by hand with one of these inputs, or fill them in under Run workflow:

```sh
gh workflow run daily.yml -R <owner>/<repo> -f <input>
```

| Input | Use |
|---|---|
| `site_only=true` | Publish changes under `web/` without collecting again |
| `report_period=weekly/2026-W48` | Regenerate the report of a week or month that has ended (`monthly/2026-11` for a month) without collecting again. Whether it has ended depends on `schedule.timezone` |
| `scheduled=true` | Skip the run when the day's data is complete. To collect on time, have an external cron service [trigger the workflow](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event) with this input |

A run started by hand without an input always collects.

## Telegram

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Add the bot to your group and send `/start@<bot username>` in the group. With privacy mode on, which is the default, a bot in a group only receives commands addressed to it ([privacy mode](https://core.telegram.org/bots/features#privacy-mode)).
3. Look up the chat ID: in the response, use `chat.id` of the message whose `chat.type` is `group` or `supergroup`.

   ```sh
   curl -s "https://api.telegram.org/bot<token>/getUpdates"
   ```

4. Save `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` as secrets.

To send messages to one topic of a group with Topics enabled:

1. Turn on Topics in the group settings. A basic group becomes a supergroup and its chat ID changes ([`migrate_to_chat_id`](https://core.telegram.org/bots/api#message)), so update `TELEGRAM_CHAT_ID`.
2. Send `/start@<bot username>` in the target topic.
3. In the `getUpdates` response above, `message.message_thread_id` of that message is the topic ID. Save it as the repository variable `TELEGRAM_THREAD_ID`.

Without `TELEGRAM_THREAD_ID`, messages go to General. If the value is not a positive integer, nothing is sent and the exit code is `2`.

The daily summary is silent. Breakout alerts make a sound, and so do streak notices, sent when the same repo gains the most stars on overall Trending for `notify.streak_min_days` or more days. If collection is interrupted or the tracking list is stale, a silent reminder comes first, and the summary follows after a successful retry that day.

## Configuration

All settings live in `config.toml`, with a comment on every key. Save the file as UTF-8. Unknown keys and out-of-range values stop the run with exit code `2`.

| Section | Controls |
|---|---|
| `[schedule]` | Time zone used to decide the snapshot date |
| `[trending]` | Trending languages and periods |
| `[search]` | Which newly created repos to collect |
| `[tracking]` | When a repo becomes dormant or active again |
| `[alerts]` | Breakout threshold and cooldown |
| `[backfill]` | API requests per run for star history backfill |
| `[notify]` | Telegram summary length, streak threshold and dashboard URL |
| `[reports]` | AI provider, model, fallback models and how many repos to summarize |
| `[i18n]` | Language of the dashboard, Telegram messages and reports: `zh-TW` or `en` |
| `[translation]` | Target language for descriptions (`target`, empty to disable), batch size, per-run limit and request interval |
| `[topics]` | GitHub topics offered as filters (`featured`); empty to hide topic filters |
| `[starcore]`, `[starfault]` | URLs of the sibling sites linked in the footer; empty to hide. `starcore.url` is also read for reviews shown on repo pages |

The run time is the `cron` line in `.github/workflows/daily.yml`.

`notes.toml` holds optional one-line notes shown on repo pages. The format is in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#作者短評) (Traditional Chinese).

## Running locally

Install [uv](https://docs.astral.sh/uv/) and run `uv sync`; details are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) (Traditional Chinese). Then:

```sh
GH_PAT=<token> uv run starstrata collect    # fetch today's snapshots
uv run starstrata ingest                    # import snapshots into SQLite
GEMINI_API_KEY=<key> uv run starstrata translate
GH_PAT=<token> uv run starstrata backfill   # star history backfill
uv run starstrata report due                # weekly / monthly reports that are due
uv run starstrata site                      # build the dashboard into _site/
```

Other commands and options are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#命令列) (Traditional Chinese).

| Exit code | Meaning |
|---|---|
| `0` | Success |
| `1` | Partial failure: a data source failed, the API rate limit ran out, a report summary failed, or Telegram failed. Data already fetched is kept |
| `2` | Invalid arguments, configuration or data file format, or a missing required environment variable |

## Troubleshooting and known limitations

- **Descriptions stay in English**: text without a translation is shown as is and retried every day, at most `translation.max_per_run` per run. Gemini's free tier often answers `503` under load. After you change `translation.target`, translation starts from scratch.
- **Trending stops updating**: Trending has no official API, so starstrata parses the HTML page. A GitHub page redesign can break it until the parser is updated; Search and repo snapshots keep working.
- **Star history looks lower than expected**: the star history API only counts users who still star the repo. Backfill is limited per run, so older repos fill in over several days.
- **A repo page shows "not found"**: old bookmarks break after a rename; search for the current `owner/name`.
- **The workflow failed**: when Telegram is set up, the group gets a message with the run link. Failed `site_only` builds are not reported.
- Archiving old snapshots is not implemented yet. Removing a day from `data/` removes that day from the database on the next rebuild.

## Development

Design, data formats and tests are documented in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) (Traditional Chinese). Requirements are in [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) (Traditional Chinese).

## License

[MIT](LICENSE)

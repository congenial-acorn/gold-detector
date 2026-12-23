## [1.12.1]

### Fixed
Added a delay between end of Infrastructure Failure and database record deletion to prevent duplicate alerts when data sources are flaky.

## [1.12.0]

### Added
- **Configurable stock threshold**: `/set_preferences stock_threshold <commodity> [tons]` sets the minimum stock that triggers an alert, per user or per server. Defaults are unchanged (Gold/Palladium 15,000 tons, Silver 50,000 tons); omitting `tons` resets to the default. Stock is now filtered per recipient at dispatch instead of at scan time.

### Fixed
- **Missed alerts from stale EDSM faction data**: Stations Inara lists as in Infrastructure Failure are no longer rejected when EDSM's faction snapshot lags behind.

### Changed
- **Inara-driven market lifecycle**: The owning faction and its Infrastructure Failure state now come from Inara (station market page and star system page) for the whole episode lifecycle. EDSM is still used for station type, system `id64`, and BGS supply warnings.

## [1.11.1] - 2026-11-19

### Fixed
- Fixed duplicate alerts caused by inconsistent API data.

### Changed
- Changed API request structure to avoid stale caches.

## [1.11.0] - 2026-11-16

### Fixed
- **False alerts from stale faction states**: Once a market has been exposed by reduced prices, a return to normal prices no longer triggers another hidden-market alert while faction data still reports Infrastructure Failure.

### Changed
- **Persistent market lifecycle**: The database now tracks hidden, exposed, and ended-pending-sync markets across scans and restarts. Tracked stations remain monitored even after disappearing from discovery results. Records are purged only when the owning faction no longer reports Infrastructure Failure and market prices are normal.
- **Existing database migration**: Existing records retain their server and DM delivery history and require fresh market and faction observations before further alerts.
- **Alert eligibility**: Low stock, failed fetches, and missing or malformed observations no longer erase episode history. Both server and DM alerts require a currently eligible hidden market.

## [1.10.2]

### Fixed
- **Station type preferences**: Fixed an issue where Dodec starports were excluded from the starport category.

## [1.10.1] - 2026-10-26

### Fixed
- Bumped `certifi` to `2026.10.19` to resolve security issues.

## [1.10.0] - 2026-08-13

### Added
- **Automated offsite state backups**: The bot can now back up guild preferences, guild opt-outs, and DM subscriptions to a private Git repository on startup and at a configurable interval. Configure it with `BACKUP_GIT_REMOTE`, `BACKUP_CHECKOUT_PATH`, and `BACKUP_INTERVAL_SECONDS`.

### Fixed
- **Empty-state backup startup**: Backups now succeed before any state files have been created instead of failing when Git receives unmatched file paths.

### Technical Details
- Backup snapshots run inside the bot and share a lock with all three JSON stores, preventing snapshots from overlapping state writes. Git network operations run after the lock is released.
- Repository safety checks validate the fetch and push destinations, restrict every commit and reachable history entry to the three approved state files, preserve unpushed snapshots across retries, and stop cleanly with the bot.
- `market_database.json`, environment secrets, and unrelated files are excluded from backups.
- 148 tests passing with no ruff, mypy, or LSP regressions.

## [1.9.0] - 2026-07-31

### Added
- **Verified BGS supply warnings**: Market alerts now identify supply-reducing faction states beyond Infrastructure Failure.
- **EDSM and Spansh data clients**: Station metadata, controlling factions, faction states, and PowerPlay status now come from dedicated EDSM and Spansh API calls instead of being scraped from Inara pages.

### Changed
- **PowerPlay lookup flow**: The monitor resolves each system's `id64` through EDSM and queries Spansh for its controlling power, state, and control progress. Authoritative unoccupied systems clear stale PowerPlay data; failed or malformed refreshes preserve the last known valid block.
- **Station type resolution**: Alert filtering now uses EDSM station metadata. Asteroid bases and megaships are classified as starports so they match existing starport preferences.

### Fixed
- **Preference command permissions**: Server preference changes now check the invoking interaction's permissions rather than relying on potentially incomplete cached member data.


## [1.8.2] - 2026-07-09

### Fixed
- **Duplicate alerts after transient network failures**: When a nearest-stations list page failed to fetch (e.g. a brief network outage), stations that would have been discovered from it were silently absent from the scan. The existing one-scan grace only covered station-market page errors, not nearest-stations list-page errors. Affected stations were pruned and their `sent_to` state wiped, so the next successful scan re-alerted every recipient as if the opportunity were brand new.

### Technical Details
- `get_station_market_urls` now returns `(market_urls, failed_near_urls)` so the caller knows when the scan was partial. `end_scan` gains a `skip_prune` flag; `monitor_metals` passes `skip_prune=True` when any list page failed, so a partial scan makes zero deletion decisions. Normal pruning resumes on the next full scan. 105 tests passing.

## [1.8.1] - 2026-07-04

### Fixed
- **Shared MarketDatabase between monitor and messenger**: bot.py and gold.py each created their own `MarketDatabase` instance pointing at the same file, so dispatch read from a stale in-memory cache that never saw the monitor's fresh writes. First-discovery stations were invisible to alert dispatch — the monitor wrote them, but the messenger's frozen cache meant they were never iterated. Now bot.py's `market_db` is threaded through `GoldRunner` into `gold.main()` so both sides share one instance, one cache, and one lock.

### Technical Details
- `gold.main()` accepts an optional `market_db` parameter (defaults to creating its own for standalone `python gold.py`). `GoldRunner` accepts a `market_db` kwarg and forwards it to `gold.main(market_db=self.market_db)`. `bot.py` passes its existing `market_db` — the same instance held by `DiscordMessenger` — into `GoldRunner`.
- 7 new tests in `tests/test_gold_runner.py` covering external-instance forwarding, standalone fallback, GoldRunner storage and pass-through, backward-compat defaults, and an end-to-end invariant proving monitor writes are visible to dispatch reads on a shared instance. 101 tests passing.

## [1.8.0] - 2026-06-30

### Changed
- **Opportunity-based alert lifecycle**: Each market opportunity now generates exactly one alert per recipient (server or DM) while it remains active. A new alert only fires if the opportunity expires — price or stock drops back below threshold — and later reappears. This replaces the fixed 48-hour cooldown system and eliminates repeated pings for ongoing opportunities.
- **Removed `COOLDOWN_HOURS` setting**: No longer used. The `cooldown_hours`/`cooldown_seconds` config and its env var were removed along with the per-recipient cooldown tracking they controlled.
- **PowerPlay append info rides on the parent market message**: Appended PowerPlay merit info no longer carries its own per-recipient cooldown state; it is sent alongside the market alert it supplements.

### Added
- **One-scan grace for transient station fetch failures**: Stations that return HTTP errors or fail to parse during a scan are exempt from pruning for one cycle, preventing duplicate alerts when a station briefly fails to fetch and then recovers on the next scan.

### Fixed
- **Race condition in dispatch**: Dispatch now iterates over a deep copy of the database snapshot, preventing concurrent monitor-thread writes and mid-dispatch sent-state updates from mutating the live data.
- **Legacy JSON compatibility**: Database loads now guard against missing `stations` and `metals` keys when reading older JSON files.
- **Malformed stock values**: Non-numeric stock strings from Inara are coerced to zero instead of crashing the scan.

### Technical Details
- **In-memory cache in MarketDatabase**: Read paths now read from `self._data` under the lock instead of reloading from disk on every operation, matching the pattern used by the guild preferences, subscriber, and opt-out stores. Writes mutate the cache in place and revert from disk on save failure to keep cache and disk consistent.
- **Sent-state gating**: Each metal record holds `sent_to={"guild": {id: bool}, "user": {id: bool}}`. `write_market_entry` is an upsert that stores only stock, preserving existing sent-state. Only threshold-passing metals are written; pass/fail state is not persisted. Dispatch checks `has_market_alert_been_sent` per recipient and batch-marks with `mark_market_alerts_sent_batch` after a successful send. System-level PowerPlay blocks intentionally carry no `sent_to` — they are appended to market messages only.
- **Pruning**: `prune_stale` takes a `current_opportunities` set of threshold-passing `(system, station, metal)` tuples plus a `failed_urls` set of station URLs that errored this cycle. A metal is pruned if absent from `current_opportunities` AND its station's URL is not in `failed_urls`. `failed_urls=None` (legacy callers/tests) disables the grace period.
- 91 tests passing with no new ruff, black, or mypy regressions.

## [1.7.3] - 2026-06-28

### Fixed
- **Discord message splitting**: Preserves masked Inara links when splitting long alerts across multiple Discord messages.

## [1.7.2] - 2026-06-28

### Fixed
- **Message length**: Fixed issue where messages could exceed 2000 characters and fail to send to Discord.

## [1.7.1] - 2026-06-20

### Changed
- **Masked links**: Messages now use masked links for system and station Inara pages to reduce walls of text.

## [1.7.0] - 2026-06-15

### Added
- **Silver monitoring**: The bot now monitors Silver alongside Gold and Palladium. Filter Silver alerts with `/set_preferences commodity Silver`.

### Changed
- **Per-commodity stock thresholds**: Each commodity now has its own stock threshold. Gold and Palladium require over 15,000 tons in stock to trigger an alert; Silver requires over 50,000 tons, reducing noise from low-stock Silver stations that aren't worth the trip.
- **Comma-formatted stock counts**: Stock levels in alerts now display with thousands separators (e.g. "50,000" instead of "50000") for easier reading.

### Fixed
- Removed a redundant database read during alert dispatch.

### Technical Details
- Commodity properties are defined in a central registry. The monitor, powerplay link generator, alert formatter, and preference system all derive from this single source of truth.
- Default thresholds: price above 28,000 CR, stock above 15,000 tons. Silver overrides its stock threshold to 50,000 tons.

## [1.6.1] - 2026-01-29

### Added
- **Commodity URLs in powerplay alerts**: Powerplay messages now include masked Inara commodity links for Gold and Palladium, allowing easy access to station market pages.
- **Masked commodity links generation**: When a monitored system is Fortified or Stronghold, the bot now generates and stores masked commodity links to bypass Inara's link blocking.
- **Diagnostic logging for powerplay operations**: Added detailed logging to powerplay write operations for easier troubleshooting of database issues.

### Fixed
- **Critical: Fixed database being empty after every scan** - Monitor was overwriting the entire database on each scan instead of preserving existing powerplay entries. Now properly merges new data with existing state.
- **Critical: Fixed powerplay cooldown tracking** - Cooldowns were not persisting across updates, causing duplicate powerplay alerts. Added `check_powerplay_cooldown()` and `mark_powerplay_sent()` methods to MarketDatabase to properly track and preserve cooldowns.
- **Critical: Fixed powerplay systems being pruned immediately** - Powerplay systems were written to database but then removed because they weren't in `scanned_systems` (which only contains systems from station page scans). Now merges powerplay systems with scanned_systems before pruning.
- **Fixed Future handling in message dispatch** - `loop_done_from_thread` now properly awaits `Future.result()` with timeout, preventing potential blocking issues.
- **Strip unicode variation selectors from system names** - System names now have unicode variation selectors (U+FE00-U+FE0F) stripped to prevent duplicate entries with slight name variations.

### Changed
- **Comprehensive test coverage expansion**:
  - Added tests for commodity links functionality in powerplay alerts
  - Added batch testing for powerplay operations
  - Added helper tests for database operations
  - Total of 539 lines of new tests added
- **Improved test organization** - Removed orphaned test code and refactored test assertions for better maintainability.
- **Enhanced logging throughout message dispatch flow** - Added INFO and DEBUG level logs for filtering diagnostics and dispatch troubleshooting.

### Technical Details
- Powerplay entries now include `commodity_urls` field with masked links for Gold and Palladium
- Database write operations preserve cooldown state across updates
- Powerplay systems are tracked independently and merged with scanned systems to prevent data loss
- All database operations maintain atomic write guarantees

---

## [1.6.0] - 2026-01-28

### Added
- **Implemented MarketDatabase class** with atomic writes for persistent storage of market data, powerplay entries, and cooldown tracking. The database now serves as the single source of truth, replacing multiple JSON files.

### Changed
- **Major architectural refactor to database-driven message dispatch**:
  - Messages now flow: scan → write to DB → dispatch from DB → send
  - Cooldown checking and marking handled directly by MarketDatabase
  - Removed `send_to_discord()` calls from monitor.py and powerplay.py
  - Implemented per-recipient dispatch behavior with data-level filtering
  - All filtering logic now inline in messaging, removing message_filters.py module
- **Removed legacy cooldown infrastructure**:
  - Deprecated CooldownService class removed (~70 lines)
  - Removed server_cooldowns.json and user_cooldowns.json files
  - Removed snapshot_cooldowns() method
  - Cooldown tracking fully integrated into MarketDatabase
- **Cleaned up vestigial code**:
  - Removed unused send_to_discord() function
  - Removed unused imports and variables throughout codebase
  - Fixed type hints consistency
  - Removed commented-out code in powerplay.py
- **Improved test coverage**:
  - Added comprehensive tests for MarketDatabase class
  - Updated tests for database-driven message dispatch
  - Refactored test assertions for inline filtering logic
  - All 53 tests passing with no new mypy or ruff errors

### Technical Details
- MarketDatabase provides atomic write operations to prevent data corruption
- Per-recipient dispatch allows granular control over which entries each user/server receives
- Inline filtering logic replaces the deprecated message_filters.py module
- Database-driven architecture enables better crash recovery and state persistence

### Performance Impact
- Reduced duplicate cooldown tracking by centralizing in database
- Eliminated JSON file I/O for cooldown state during normal operation
- Atomic database writes prevent partial state updates

---

## [1.5.2] - 2026-1-1

Happy New Year! 🎉

### Added
- Added `/diagnose` command to check if channel permissions are set properly.

### Fixed
- Removed debug powerplay message to reduce spam and unneeded pings.
- Fixed bot permissions. See top of README for details.

## [1.5.1] - 2025-12-28

### Fixed
- Fixed various bugs and errors to prevent possible crashes.
- Fixed typos in messages.

## [1.5.0] - 2025-12-25
### Added
- New `/set_preferences` slash command group lets users and servers filter alerts by station type, commodity (Gold/Palladium), and preferred Powerplay leaders; filters apply to both server posts and DMs.
- Powerplay awareness: when a monitored system is Fortified or Stronghold, the bot posts merit guidance with masked Inara commodity links and skips unoccupied systems.
- Hardened HTTP client now rate-limits all outbound requests, handles 429 backoff, and surfaces IP block errors for easier debugging.

### Changed
- Reduced Discord spam by aggregating hidden-market alerts per system (single system heading with multiple stations/metals) instead of repeating "Hidden market detected" for each station.
- Ping cycle is now tied to the scan cycle so servers only get pings when they actually received alerts in that pass.

## [1.4.1] - 2025-12-18
### Fixed
- Ensured some slash commands (`/alerts_on`, `/alerts_off`, `/help`, `/ping`) are available in both guilds and DMs by explicitly allowing user installs and DM/private-channel contexts, while keeping guild-only commands gated to servers.
- `/alerts_on` now tells users when the confirmation DM could not be delivered so they can check Message Requests or server DM privacy settings.
- `/show_alert_settings` is now only visible in servers as intended. 


## [1.4.0]
### Added
- Added `/server_ping_off` and `/server_ping_on` commands so servers can suppress @role pings without disabling alert messages entirely.

## [1.3.1]
### Fixed
- Fixed issue where servers would recieve pings despite not recieving any alerts.

## [1.3.0] - 2025-12-14
### Added
- Modularized bot into services (`config`, `services`, `messaging`, `gold_runner`, command modules) for cleaner composition and future testing.
- Added centralized JSON-backed state stores with locks for guild prefs, opt-outs, subscribers, and cooldowns.

### Changed
- `bot.py` is now a thin wiring layer that builds settings/logging, registers commands, and starts background tasks.
- Dispatcher/ping/DM logic now lives in `DiscordMessenger` with explicit queues and cooldown snapshotting.

### Fixed
- Server-only slash commands are now gated to guild installs (`allowed_installs(guilds=True, users=False)`) so they do not appear for user installs in other servers.

## [1.2.6] - 2025-12-10
### Added
- **Added Palladium monitoring.** The bot now monitors both Gold and Palladium markets.

## [1.2.5] - 2025-12-08
### Fixed
- **Prevented tight restart loop when gold.py exits.** `bot.py` now treats an unexpected return from `gold.main()` as a failure that follows the existing backoff instead of instant restarts.

## [1.2.4] - 2025-11-18
### Fixed
- **Critical: Fixed unsafe guild member lookup causing permission check failures.** The bot now properly validates `client.user` and uses `guild.me` directly instead of potentially failing back to incorrect permissions. Added detailed permission logging for debugging.
- **Critical: Fixed race condition in ping tracking system.** Added thread-safe locking (`_sent_guilds_lock`) to protect the `_sent_since_last_loop_by_guild` set from concurrent access between the dispatcher loop and gold.py's thread, preventing lost or duplicate pings.
- **Critical: Fixed DM cooldown being applied before message delivery.** Cooldowns are now only updated after successful message sends, preventing situations where users miss messages due to failed sends being counted against their cooldown.
- **Critical: Fixed cooldown state loss on bot crashes.** Implemented atomic file writes with temp files and immediate persistence after each cooldown update, reducing potential data loss from 60 seconds to <1 second. Prevents duplicate messages being sent to servers/users after bot restarts.
- **Fixed DM error handling and subscriber cleanup.** Added specific exception handling for `discord.NotFound`, `discord.Forbidden`, and `discord.HTTPException`. Users with deleted accounts or blocked DMs are now properly unsubscribed, while temporary errors (rate limits) no longer cause unsubscriptions.
- **Fixed race conditions in ping loop.** Added comprehensive exception handling for `discord.Forbidden`, `discord.HTTPException`, and unexpected errors in `_ping_loop()`, with detailed logging for all failure paths.
- **Fixed unbounded queue growth risk.** Added configurable size limits to message and ping queues (default: 100, configurable via `DISCORD_QUEUE_MAX_SIZE` env var) with backpressure handling. Messages are now dropped with warnings during API outages rather than causing memory exhaustion.
- **Fixed slash command error handler suppressing errors.** Improved error handling to properly log all errors, send user-friendly messages, and only apply special handling for cooldown errors. Users now receive clear error messages instead of generic Discord timeouts.

### Changed
- Enhanced logging throughout bot.py with detailed error messages and context for easier debugging.
- Queue emitters now handle backpressure gracefully when Discord API is unavailable.
- Cooldown persistence now uses atomic file operations (write to temp file + rename) for safer crash recovery.
- Background cooldown snapshot loop converted to "belt-and-suspenders" safety net since cooldowns are now persisted immediately.

### Technical Details
- Added `_sent_guilds_lock` (threading.Lock) for thread-safe ping tracking.
- Added `_persist_server_cooldowns()` and `_persist_user_cooldowns()` helper functions.
- Refactored `_dm_subscribers_broadcast()` to handle cooldowns and errors correctly.
- Removed deprecated `_dm_should_send_and_update()` function.
- Improved `_resolve_sendable_channel()` with proper null checks and detailed permission logging.

## [1.2.3] - 2025-11-10
### Added
- Comprehensive structured logging with timestamps, log levels, and proper formatting.
- Added `LOG_LEVEL` environment variable to control logging verbosity (DEBUG, INFO, WARNING, ERROR).
- Automatic detection and logging of Inara IP blocks with clear error messages and contact information.
- Discord connection event logging (disconnects, reconnections, errors, guild joins/removals).
- Detailed HTTP request/response logging at DEBUG level.
- Scan cycle metrics showing stations checked and alerts sent per cycle.

### Changed
- Replaced basic print statements with Python's logging module throughout bot.py and gold.py.
- Enhanced error messages with stack traces for easier debugging.
- Improved crash handling with error categorization (IP blocks, rate limits, network errors).
- Track consecutive failure count and warn when errors accumulate.
- Better handling of multi-line log messages to prevent log confusion.

### Fix
- Fixed logging configuration order to properly load LOG_LEVEL from .env file.
- Improved error logging with exception details for all HTTP operations.

## [1.2.2] - 2025-10-25
### Changed
- Restored the monitoring loop's default 30-minute sleep and allow overriding it with the `GOLD_MONITOR_INTERVAL_SECONDS` environment variable. (#5)

### Fix
- Skip Inara stations that are missing header links or pricing data to avoid crashes when parsing HTML. (#4)
- Reuse the cached cooldown timedelta inside the monitor loop so duplicate alerts are not emitted prematurely. (#6)
- Reset the Discord background startup flag if initialization fails, ensuring background tasks can restart cleanly. (#8)

## [1.2.1] - 2025-10-18
### Fix
- Fixed issue causing role pings to be sent even when no messages were received from the bot.

## [1.2.0] - 2025-10-12
### Added
- Added new slash commands to set a custom alert channel and role.
- If these are not set it will still default to #market-watch and @Market Alert.
- Added `/help`.

## [1.1.1] - 2025-10-11
### Fix
- Reduced number of pings per message group.

## [1.1.0] - 2025-10-11
### Added
- Added user installation. The Discord bot can now send direct messages (DMs) to users.
- Implemented new slash commands for easier interaction.
- Implemented a way for the developer to send occasional updates to users. This will be used to notify users about changes to the bot.

### Changed
- Improved request handling to avoid HTTP 429 (rate-limit) errors.
- Improved crash handling.
  

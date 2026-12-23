import datetime
import logging
import os
import time
from typing import Dict, List, Optional

from bs4 import BeautifulSoup, Tag
from requests import RequestException

from gold_detector.commodities import get_commodity
from gold_detector.edsm_client import (
    EdsmDataError,
    clear_station_cache,
    get_station_type,
)
from gold_detector.emitter import emit_loop_done
from gold_detector.http_client import http_get
from gold_detector.inara_client import (
    InaraDataError,
    InaraSystemFactions,
    fetch_system_factions,
    get_station_market_urls,
    parse_station_owner,
)
from gold_detector.market_database import MarketDatabase
from gold_detector.powerplay import get_powerplay_status

logger = logging.getLogger("gold.monitor")

MONITOR_INTERVAL_SECONDS = float(os.getenv("GOLD_MONITOR_INTERVAL_SECONDS", str(1800)))


def _parse_header(soup: BeautifulSoup, url: str) -> tuple[str, str, str] | None:
    header = soup.find("h2")
    if not isinstance(header, Tag):
        logger.warning("Missing <h2> header on %s; skipping", url)
        return None

    a_tags = [
        anchor for anchor in header.find_all("a", href=True) if isinstance(anchor, Tag)
    ]
    if len(a_tags) < 2:
        logger.warning("Incomplete header links on %s; skipping", url)
        return None

    system_href = a_tags[1].get("href")
    if not isinstance(system_href, str):
        logger.warning("Invalid system link on %s; skipping", url)
        return None

    st_name = a_tags[0].get_text(strip=True)
    system_name = a_tags[1].get_text(strip=True)
    system_address = f"https://inara.cz{system_href}"
    return st_name, system_name, system_address


def _extract_price_and_stock(row):
    cells = row.find_all("td")
    if len(cells) < 5:
        return None, None
    try:
        buy_price = int(cells[3].get("data-order"))
        stock = int(cells[4].get("data-order"))
    except (TypeError, ValueError):
        return None, None
    return buy_price, stock


def _station_faction_state(
    soup: BeautifulSoup,
    station_name: str,
    system_address: str,
    factions: dict[str, InaraSystemFactions],
) -> tuple[str | None, bool | None]:
    """Return the owner's Inara state; unknown evidence must not close an episode.

    The owner comes from the already-fetched station-market page; its active
    states come from the system page, fetched once per system per scan.
    """
    try:
        owner = parse_station_owner(soup)
        if owner is None:
            return None, None
        if system_address not in factions:
            factions[system_address] = fetch_system_factions(system_address)
        active_states = factions[system_address].get(owner.href)
        if active_states is None:
            logger.warning(
                "Owner %s (%s) of %s missing from faction table of %s",
                owner.name, owner.href, station_name, system_address,
            )
            return owner.name, None
        logger.debug(
            "Owner of %s: %s (%s) active states=%s",
            station_name, owner.name, owner.href, list(active_states),
        )
        return owner.name, any(
            state.casefold() == "infrastructure failure" for state in active_states
        )
    except (InaraDataError, RequestException):
        logger.warning(
            "Faction lookup failed for %s in %s", station_name, system_address,
            exc_info=True,
        )
        return None, None


def _update_systems(
    systems: Dict[tuple[str, str], List[str]],
    system_name: str,
    system_address: str,
    metal: str,
) -> None:
    metals = systems.setdefault((system_name, system_address), [])
    if metal not in metals:
        metals.append(metal)


def monitor_metals(near_urls, metals, market_db: Optional[MarketDatabase] = None):
    logger.info(
        "Starting monitor loop: checking %s metals",
        len(metals),
    )

    while True:
        try:
            systems: Dict[tuple[str, str], List[str]] = {}
            logger.info("=== Beginning new scan cycle ===")
            clear_station_cache()
            factions: dict[str, InaraSystemFactions] = {}

            # Begin scan if using database
            if market_db:
                market_db.begin_scan()

            # scanned_systems is kept for logging only — pruning is driven by
            # current_opportunities (threshold-passing tuples), NOT scanned_systems.
            scanned_systems = set()
            # Station URLs that errored this cycle (HTTP failure, parse failure).
            # prune_stale grants these a one-scan grace period so a transient
            # error does not wipe sent_to and re-alert recipients next cycle.
            failed_urls: set[str] = set()
            current_opportunities: set[tuple[str, str, str]] = set()
            market_urls, failed_near_urls = get_station_market_urls(near_urls)
            if market_db:
                market_urls = list(
                    dict.fromkeys(market_urls + market_db.tracked_market_urls())
                )

            stations_checked = 0

            for url in market_urls:
                try:
                    resp = http_get(url)
                    soup = BeautifulSoup(resp.text, "html.parser")

                    header = _parse_header(soup, url)
                    if not header:
                        failed_urls.add(url)
                        continue
                    st_name, system_name, system_address = header
                    stations_checked += 1

                    scanned_systems.add(system_name)
                    owner, infrastructure_failure = _station_faction_state(
                        soup, st_name, system_address, factions
                    )
                    try:
                        st_type = get_station_type(system_name, st_name)
                    except (EdsmDataError, RequestException):
                        logger.warning(
                            "EDSM station type lookup failed for %s in %s",
                            st_name, system_name, exc_info=True,
                        )
                        st_type = "Unknown"

                    for metal in metals:
                        link = soup.find("a", string=metal)
                        if not link:
                            continue

                        row = link.find_parent("tr")
                        if row is None:
                            logger.warning(
                                "No table row for %s at %s; skipping entry", metal, url
                            )
                            continue

                        buy_price, stock = _extract_price_and_stock(row)
                        if buy_price is None or stock is None or buy_price <= 0:
                            logger.warning(
                                "Non-numeric price/stock for %s at %s; skipping entry",
                                metal,
                                url,
                            )
                            continue

                        logger.debug(
                            "%s @ %s: price=%s, stock=%s",
                            metal,
                            st_name,
                            buy_price,
                            stock,
                        )

                        commodity = get_commodity(metal)
                        eligible = infrastructure_failure is True
                        if market_db:
                            eligible = market_db.write_market_entry(
                                system_name=system_name,
                                system_address=system_address,
                                station_name=st_name,
                                station_type=st_type,
                                url=url,
                                metal=metal,
                                stock=stock,
                                price=buy_price,
                                owner=owner,
                                infrastructure_failure=infrastructure_failure,
                            )
                        # Stock is filtered per recipient at dispatch time.
                        if eligible and buy_price > commodity.price_threshold:
                            _update_systems(systems, system_name, system_address, metal)
                            current_opportunities.add((system_name, st_name, metal))
                            logger.info(
                                "Found: %s @ %s - price=%s, stock=%s",
                                metal, st_name, buy_price, stock,
                            )
                except Exception as exc:  # noqa: BLE001
                    logger.error(
                        "Error processing station %s: %s", url, exc, exc_info=True
                    )
                    failed_urls.add(url)
                    continue

            logger.info(
                "Scan complete: checked %s stations",
                stations_checked,
            )
            logger.info("Starting Powerplay check.")

            system_list = [
                [system_name, system_url] + found
                for (system_name, system_url), found in systems.items()
            ]
            powerplay_systems: set[str] = set()
            failed_powerplay_systems: set[str] = set()
            if market_db:
                powerplay_systems = get_powerplay_status(
                    system_list,
                    market_db=market_db,
                    failed_systems=failed_powerplay_systems,
                )
                scanned_systems.update(powerplay_systems)
                logger.info(
                    "Merged powerplay systems: added %d powerplay systems to scanned set (total: %d)",
                    len(powerplay_systems),
                    len(scanned_systems),
                )
            else:
                get_powerplay_status(system_list)

            if market_db:
                if failed_near_urls:
                    logger.warning(
                        "Scan incomplete: %d nearest-stations list page(s) "
                        "failed to fetch; skipping prune to preserve sent_to",
                        len(failed_near_urls),
                    )
                market_db.end_scan(
                    current_opportunities,
                    powerplay_systems,
                    failed_urls,
                    failed_powerplay_systems=failed_powerplay_systems,
                    skip_prune=bool(failed_near_urls),
                )

            try:
                emit_loop_done()
            except Exception as exc:  # noqa: BLE001
                logger.error("Loop-done emitter failed: %s", exc, exc_info=True)

            interval_seconds = max(0.0, MONITOR_INTERVAL_SECONDS)
            minutes = interval_seconds / 60.0
            logger.info(
                "Sleeping for %.0f seconds (%.1f minutes) until next scan at %s",
                interval_seconds,
                minutes,
                datetime.datetime.now() + datetime.timedelta(seconds=interval_seconds),
            )
            time.sleep(interval_seconds)

        except Exception as exc:  # noqa: BLE001
            logger.error("Fatal error in monitor loop: %s", exc, exc_info=True)
            raise

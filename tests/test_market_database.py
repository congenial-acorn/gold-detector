import json
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gold_detector.market_database import END_CONFIRMATION_SCANS, MarketDatabase


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "market_database.json"


@pytest.fixture
def db(db_path):
    return MarketDatabase(db_path)


def load_data(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def assert_no_cooldowns(value):
    if isinstance(value, dict):
        assert "cooldowns" not in value
        for nested in value.values():
            assert_no_cooldowns(nested)
    elif isinstance(value, list):
        for nested in value:
            assert_no_cooldowns(nested)


def test_init_migrates_legacy_cooldowns_from_metals_and_powerplay(db_path):
    legacy_data = {
        "Sol": {
            "system_address": "10477373803",
            "powerplay": {
                "power": "Zachary Hudson",
                "status": "Fortified",
                "progress": 75,
                "commodity_urls": "links",
                "cooldowns": {"guild": {"1": 123.0}},
            },
            "stations": {
                "Abraham Lincoln": {
                    "station_type": "Coriolis Starport",
                    "url": "https://inara.cz/station/123",
                    "metals": {
                        "Gold": {
                            "stock": 25000,
                            "cooldowns": {"guild": {"1": 123.0}},
                        },
                        "Silver": {
                            "stock": 50000,
                            "sent_to": {"guild": {"2": True}, "user": {}},
                            "cooldowns": {"user": {"3": 456.0}},
                        },
                    },
                }
            },
        }
    }
    with open(db_path, "w", encoding="utf-8") as handle:
        json.dump(legacy_data, handle, indent=2, sort_keys=True)

    migrated = MarketDatabase(db_path)
    data = migrated.read_all_entries()

    assert_no_cooldowns(data)
    metals = data["Sol"]["stations"]["Abraham Lincoln"]["metals"]
    assert {key: metals["Gold"][key] for key in ("stock", "sent_to")} == {
        "stock": 25000,
        "sent_to": {"guild": {}, "user": {}},
    }
    assert {key: metals["Silver"][key] for key in ("stock", "sent_to")} == {
        "stock": 50000,
        "sent_to": {"guild": {"2": True}, "user": {}},
    }
    assert "cooldowns" not in load_data(db_path)["Sol"]["powerplay"]
    assert metals["Silver"]["lifecycle"]["state"] == "hidden"
    assert not migrated.is_market_alert_eligible("Sol", "Abraham Lincoln", "Silver")
    reloaded = MarketDatabase(db_path)
    assert reloaded.read_all_entries() == data


def test_init_and_prune_tolerate_missing_stations_and_metals_keys(db_path):
    malformed_data = {
        "GhostSystem": {
            "system_address": "1",
            # no "stations" key at all
        },
        "HalfSystem": {
            "system_address": "2",
            "stations": {
                "EmptyStation": {
                    "station_type": "Outpost",
                    "url": "https://inara.cz/station/1",
                    # no "metals" key
                },
            },
        },
        "LiveSystem": {
            "system_address": "3",
            "stations": {
                "Abraham Lincoln": {
                    "station_type": "Coriolis Starport",
                    "url": "https://inara.cz/station/123",
                    "metals": {
                        "Gold": {
                            "stock": 25000,
                            "sent_to": {"guild": {}, "user": {}},
                        },
                    },
                }
            },
        },
    }
    with open(db_path, "w", encoding="utf-8") as handle:
        json.dump(malformed_data, handle, indent=2, sort_keys=True)

    migrated = MarketDatabase(db_path)

    migrated.prune_stale(current_opportunities=set(), current_powerplay_systems=set())
    data = migrated.read_all_entries()
    assert set(data) == {"LiveSystem"}
    assert not migrated.is_market_alert_eligible("LiveSystem", "Abraham Lincoln", "Gold")


def test_write_market_entry_preserves_existing_sent_to_and_initializes_new(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.mark_market_alerts_sent_batch(
        [
            ("Sol", "Abraham Lincoln", "Gold", "guild", "123"),
            ("Sol", "Abraham Lincoln", "Gold", "user", "456"),
        ]
    )

    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=30000,
    )
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Silver",
        stock=60000,
    )

    data = load_data(db_path)
    metals = data["Sol"]["stations"]["Abraham Lincoln"]["metals"]
    assert {key: metals["Gold"][key] for key in ("stock", "sent_to")} == {
        "stock": 30000,
        "sent_to": {"guild": {"123": True}, "user": {"456": True}},
    }
    assert {key: metals["Silver"][key] for key in ("stock", "sent_to")} == {
        "stock": 60000,
        "sent_to": {"guild": {}, "user": {}},
    }


def test_write_powerplay_entry_never_writes_or_preserves_cooldowns(db_path):
    legacy_data = {
        "Sol": {
            "system_address": "10477373803",
            "powerplay": {
                "power": "Old Power",
                "status": "Fortified",
                "progress": 30,
                "commodity_urls": "old",
                "cooldowns": {"guild": {"1": 123.0}},
            },
            "stations": {},
        }
    }
    with open(db_path, "w", encoding="utf-8") as handle:
        json.dump(legacy_data, handle, indent=2, sort_keys=True)

    db = MarketDatabase(db_path)
    db.write_powerplay_entry(
        system_name="Sol",
        system_address="10477373803",
        power="Zachary Hudson",
        status="Stronghold",
        progress="80%",
        commodity_urls="links",
    )

    data = load_data(db_path)
    assert data["Sol"]["powerplay"] == {
        "power": "Zachary Hudson",
        "status": "Stronghold",
        "progress": "80%",
        "commodity_urls": "links",
    }


@pytest.mark.parametrize("faction_updates_first", [False, True])
def test_exposed_episode_stays_suppressed_until_both_sources_clear(
    db_path, faction_updates_first
):
    db = MarketDatabase(db_path)

    def observe(price: int, active: bool | None, stock: int = 25000) -> bool:
        return db.write_market_entry(
            "Sol", "system", "Station", "Outpost", "market", "Gold", stock,
            price=price, owner="Owner", infrastructure_failure=active,
        )

    assert observe(29000, True)
    db.mark_market_alerts_sent_batch([("Sol", "Station", "Gold", "guild", "1")])
    episode = db.read_all_entries()["Sol"]["stations"]["Station"]["metals"]["Gold"][
        "lifecycle"
    ]["episode_id"]
    # Stock no longer gates eligibility; recipients filter it at dispatch.
    assert observe(29000, True, stock=1)
    assert not observe(2900, True)
    db.end_scan(set(), set())
    db = MarketDatabase(db_path)
    assert not observe(29000, None)
    assert not observe(0, False)
    assert not observe(2900 if faction_updates_first else 29000, not faction_updates_first)
    assert not observe(29000, True)
    entry = db.read_all_entries()["Sol"]["stations"]["Station"]["metals"]["Gold"]
    assert entry["lifecycle"]["state"] == "ended_pending_sync"
    assert entry["lifecycle"]["episode_id"] == episode
    assert entry["sent_to"]["guild"] == {"1": True}
    db.write_powerplay_entry("Sol", "system", "Power", "Stronghold", "50%")

    for _ in range(END_CONFIRMATION_SCANS - 1):
        assert not observe(29000, False)
    entry = db.read_all_entries()["Sol"]["stations"]["Station"]["metals"]["Gold"]
    assert entry["sent_to"]["guild"] == {"1": True}
    assert not observe(29000, False)
    assert db.read_all_entries()["Sol"]["stations"] == {}
    assert db.read_all_entries()["Sol"]["powerplay"]["status"] == "Stronghold"
    assert not observe(29000, False)  # Stale discovery cannot recreate the record.
    assert observe(29000, True)
    assert not db.has_market_alert_been_sent("Sol", "Station", "Gold", "guild", "1")
    assert db.read_all_entries()["Sol"]["stations"]["Station"]["metals"]["Gold"][
        "lifecycle"
    ]["episode_id"] != episode


def test_transient_end_reading_keeps_hidden_episode_and_delivery_history(db):
    def observe(active: bool | None) -> bool:
        return db.write_market_entry(
            "Sol", "system", "Station", "Outpost", "market", "Gold", 25000,
            price=29000, owner="Owner", infrastructure_failure=active,
        )

    def lifecycle() -> dict[str, Any]:
        return db.read_all_entries()["Sol"]["stations"]["Station"]["metals"][
            "Gold"
        ]["lifecycle"]

    assert observe(True)
    db.mark_market_alerts_sent_batch([("Sol", "Station", "Gold", "user", "1")])
    episode = lifecycle()["episode_id"]

    assert not observe(False)
    assert lifecycle()["state"] == "hidden"
    assert observe(True)
    assert lifecycle()["episode_id"] == episode
    assert db.has_market_alert_been_sent("Sol", "Station", "Gold", "user", "1")

    # Unknown faction evidence neither confirms nor resets a pending end.
    assert not observe(False)
    assert not observe(None)
    for _ in range(END_CONFIRMATION_SCANS - 2):
        assert not observe(False)
    assert lifecycle()["end_observations"] == END_CONFIRMATION_SCANS - 1
    assert not observe(False)
    assert db.read_all_entries() == {}


def test_legacy_lifecycle_without_end_observations_requires_confirmation(db_path):
    legacy = MarketDatabase(db_path)
    assert legacy.write_market_entry(
        "Sol", "system", "Station", "Outpost", "market", "Gold", 25000,
        price=29000, owner="Owner", infrastructure_failure=True,
    )
    data = load_data(db_path)
    del data["Sol"]["stations"]["Station"]["metals"]["Gold"]["lifecycle"][
        "end_observations"
    ]
    with open(db_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle)

    db = MarketDatabase(db_path)
    for _ in range(END_CONFIRMATION_SCANS - 1):
        db.write_market_entry(
            "Sol", "system", "Station", "Outpost", "market", "Gold", 25000,
            price=29000, owner="Owner", infrastructure_failure=False,
        )
    assert "Station" in db.read_all_entries()["Sol"]["stations"]


def test_mark_market_alerts_sent_batch_and_has_market_alert_been_sent(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )

    db.mark_market_alerts_sent_batch(
        [
            ("Sol", "Abraham Lincoln", "Gold", "guild", "123"),
            ("Sol", "Abraham Lincoln", "Gold", "guild", "789"),
            ("Sol", "Abraham Lincoln", "Gold", "user", "456"),
        ]
    )

    assert (
        db.has_market_alert_been_sent("Sol", "Abraham Lincoln", "Gold", "guild", "123")
        is True
    )
    assert (
        db.has_market_alert_been_sent("Sol", "Abraham Lincoln", "Gold", "guild", "789")
        is True
    )
    assert (
        db.has_market_alert_been_sent("Sol", "Abraham Lincoln", "Gold", "user", "456")
        is True
    )
    assert (
        db.has_market_alert_been_sent("Sol", "Abraham Lincoln", "Gold", "guild", "456")
        is False
    )
    assert (
        db.has_market_alert_been_sent("Sol", "Abraham Lincoln", "Gold", "user", "123")
        is False
    )
    assert (
        db.has_market_alert_been_sent("Sol", "Abraham Lincoln", "Gold", "guild", "999")
        is False
    )

    reloaded = MarketDatabase(db_path)
    assert (
        reloaded.has_market_alert_been_sent(
            "Sol", "Abraham Lincoln", "Gold", "guild", "123"
        )
        is True
    )


def test_prune_stale_preserves_unresolved_episodes_and_delivery_history(
    db, db_path
):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Silver",
        stock=60000,
    )
    db.write_market_entry(
        system_name="Alpha Centauri",
        system_address="123456789",
        station_name="Hutton Orbital",
        station_type="Outpost",
        url="https://inara.cz/station/789",
        metal="Palladium",
        stock=16000,
    )
    db.mark_market_alerts_sent_batch(
        [
            ("Sol", "Abraham Lincoln", "Gold", "guild", "123"),
            ("Sol", "Abraham Lincoln", "Silver", "user", "456"),
            ("Alpha Centauri", "Hutton Orbital", "Palladium", "guild", "999"),
        ]
    )

    db.prune_stale({("Sol", "Abraham Lincoln", "Silver")})

    data = load_data(db_path)
    metals = data["Sol"]["stations"]["Abraham Lincoln"]["metals"]
    assert set(metals) == {"Gold", "Silver"}
    assert metals["Gold"]["sent_to"] == {"guild": {"123": True}, "user": {}}
    assert metals["Silver"]["sent_to"] == {"guild": {}, "user": {"456": True}}
    assert "Alpha Centauri" in data


def test_prune_stale_removes_powerplay_for_absent_systems_but_preserves_stations(
    db, db_path
):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.write_powerplay_entry(
        system_name="Sol",
        system_address="10477373803",
        power="Zachary Hudson",
        status="Fortified",
        progress=75,
        commodity_urls="links",
    )

    db.prune_stale(
        {("Sol", "Abraham Lincoln", "Gold")}, current_powerplay_systems=set()
    )

    data = load_data(db_path)
    assert "powerplay" not in data["Sol"]
    assert (
        data["Sol"]["stations"]["Abraham Lincoln"]["metals"]["Gold"]["stock"] == 25000
    )


def test_end_scan_preserves_powerplay_when_refresh_failed(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Starport (Orbis Starport)",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.write_powerplay_entry(
        system_name="Sol",
        system_address="10477373803",
        power="Jerome Archer",
        status="Stronghold",
        progress="63.2%",
        commodity_urls="links",
    )

    db.begin_scan()
    db.end_scan(
        {("Sol", "Abraham Lincoln", "Gold")},
        powerplay_systems=set(),
        failed_powerplay_systems={"Sol"},
    )

    assert load_data(db_path)["Sol"]["powerplay"]["status"] == "Stronghold"


def test_prune_stale_keeps_metals_when_station_fetch_errored(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.mark_market_alerts_sent_batch([("Sol", "Abraham Lincoln", "Gold", "guild", "1")])

    db.prune_stale(set(), failed_urls={"https://inara.cz/station/123"})

    data = load_data(db_path)
    metals = data["Sol"]["stations"]["Abraham Lincoln"]["metals"]
    assert "Gold" in metals
    assert metals["Gold"]["sent_to"] == {"guild": {"1": True}, "user": {}}


def test_prune_stale_keeps_metals_when_no_error_and_below_threshold(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Silver",
        stock=60000,
    )

    db.prune_stale({("Sol", "Abraham Lincoln", "Silver")}, failed_urls=set())

    data = load_data(db_path)
    metals = data["Sol"]["stations"]["Abraham Lincoln"]["metals"]
    assert "Gold" in metals
    assert "Silver" in metals


def test_prune_stale_preserves_history_after_fetch_recovers(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.mark_market_alerts_sent_batch([("Sol", "Abraham Lincoln", "Gold", "guild", "1")])

    db.prune_stale(set(), failed_urls={"https://inara.cz/station/123"})
    data = load_data(db_path)
    assert "Gold" in data["Sol"]["stations"]["Abraham Lincoln"]["metals"]

    db.prune_stale(set(), failed_urls=set())
    data = load_data(db_path)
    assert data["Sol"]["stations"]["Abraham Lincoln"]["metals"]["Gold"]["sent_to"] == {
        "guild": {"1": True}, "user": {}
    }


def test_end_scan_forwards_failed_urls_for_grace_period(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )

    db.begin_scan()
    db.end_scan(set(), set(), failed_urls={"https://inara.cz/station/123"})

    data = load_data(db_path)
    assert "Gold" in data["Sol"]["stations"]["Abraham Lincoln"]["metals"]


def test_end_scan_skip_prune_preserves_entries_on_partial_scan(db, db_path):
    """When skip_prune=True (partial scan), entries are preserved even though
    they are absent from current_opportunities — prevents a sent_to wipe when a
    nearest-stations list page failed to fetch and the scan could not see all
    known stations.
    """
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.mark_market_alerts_sent_batch([("Sol", "Abraham Lincoln", "Gold", "guild", "1")])

    db.begin_scan()
    db.end_scan(set(), set(), failed_urls=set(), skip_prune=True)

    data = load_data(db_path)
    metals = data["Sol"]["stations"]["Abraham Lincoln"]["metals"]
    assert "Gold" in metals
    assert metals["Gold"]["sent_to"] == {"guild": {"1": True}, "user": {}}


def test_end_scan_uses_opportunity_and_powerplay_sets(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.write_market_entry(
        system_name="Alpha Centauri",
        system_address="123456789",
        station_name="Hutton Orbital",
        station_type="Outpost",
        url="https://inara.cz/station/789",
        metal="Palladium",
        stock=16000,
    )
    db.write_powerplay_entry(
        system_name="Sol",
        system_address="10477373803",
        power="Zachary Hudson",
        status="Fortified",
        progress=75,
        commodity_urls="links",
    )
    db.write_powerplay_entry(
        system_name="Alpha Centauri",
        system_address="123456789",
        power="Aisling Duval",
        status="Stronghold",
        progress=55,
        commodity_urls="links",
    )

    db.begin_scan()
    db.end_scan({("Sol", "Abraham Lincoln", "Gold")}, {"Sol"})

    data = load_data(db_path)
    assert "Sol" in data
    assert "Alpha Centauri" in data
    assert "powerplay" not in data["Alpha Centauri"]
    assert data["Sol"]["powerplay"]["power"] == "Zachary Hudson"


def test_concurrent_writes_and_batch_marks_do_not_corrupt_file(db, db_path):
    errors = []

    def write_many(system_name, station_name, metal):
        try:
            for index in range(10):
                db.write_market_entry(
                    system_name=system_name,
                    system_address=f"addr-{system_name}",
                    station_name=station_name,
                    station_type="Starport",
                    url=f"https://inara.cz/station/{station_name}",
                    metal=metal,
                    stock=1000 + index,
                )
                db.mark_market_alerts_sent_batch(
                    [(system_name, station_name, metal, "guild", str(index))]
                )
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=write_many, args=("Sol", "Station1", "Gold")),
        threading.Thread(target=write_many, args=("Sol", "Station2", "Silver")),
        threading.Thread(target=write_many, args=("Achenar", "Station3", "Palladium")),
    ]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    data = load_data(db_path)
    assert "Sol" in data
    assert "Achenar" in data
    assert data["Sol"]["stations"]["Station1"]["metals"]["Gold"]["sent_to"]["guild"]


def test_clear_powerplay_entry_removes_powerplay_but_preserves_stations(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    db.write_powerplay_entry(
        system_name="Sol",
        system_address="10477373803",
        power="Zachary Hudson",
        status="Fortified",
        progress=75,
        commodity_urls="links",
    )

    db.clear_powerplay_entry("Sol")

    data = load_data(db_path)
    assert "powerplay" not in data["Sol"]
    assert (
        data["Sol"]["stations"]["Abraham Lincoln"]["metals"]["Gold"]["stock"] == 25000
    )


def test_clear_powerplay_entry_noop_when_system_absent(db):
    db.clear_powerplay_entry("Nonexistent")
    assert db.read_all_entries() == {}


def test_clear_powerplay_entry_noop_when_no_powerplay_key(db, db_path):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )

    db.clear_powerplay_entry("Sol")

    data = load_data(db_path)
    assert "powerplay" not in data["Sol"]
    assert "Gold" in data["Sol"]["stations"]["Abraham Lincoln"]["metals"]


def test_atomic_write_does_not_replace_existing_file_on_save_failure(
    db, db_path, monkeypatch
):
    db.write_market_entry(
        system_name="Sol",
        system_address="10477373803",
        station_name="Abraham Lincoln",
        station_type="Coriolis Starport",
        url="https://inara.cz/station/123",
        metal="Gold",
        stock=25000,
    )
    original = db_path.read_text(encoding="utf-8")
    original_dump = json.dump

    def crash_dump(*args, **kwargs):
        raise RuntimeError("Simulated crash")

    monkeypatch.setattr(json, "dump", crash_dump)
    with pytest.raises(RuntimeError):
        db.write_market_entry(
            system_name="Sol",
            system_address="10477373803",
            station_name="Abraham Lincoln",
            station_type="Coriolis Starport",
            url="https://inara.cz/station/123",
            metal="Gold",
            stock=30000,
        )
    monkeypatch.setattr(json, "dump", original_dump)

    assert db_path.read_text(encoding="utf-8") == original
    assert not db_path.with_suffix(db_path.suffix + ".tmp").exists()

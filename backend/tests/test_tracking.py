from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import FakeIgnav

from flight_hunter.fx import Fx
from flight_hunter.models import SavedInput, SearchRequest
from flight_hunter.providers import build
from flight_hunter.tracking import USAGE, Tracker

NOW = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
WANTED = (date(2027, 3, 10), date(2027, 3, 24))


@pytest.fixture
def track(make_fetcher, storage):
    """Saves a search and returns a function that checks it, days later, against a price function."""
    fares = {}
    fake = FakeIgnav(lambda o, d, dep, ret: fares["now"](dep, ret))

    def start(target=None, overrides=None, **request):
        fetcher = make_fetcher(fake, cache_ttl_seconds=0, **(overrides or {}))
        tracker = Tracker(storage, build(fetcher), Fx(fetcher), fetcher.settings)
        fields = {"origin": "BSB", "destination": "HKG", "departure_date": WANTED[0], "return_date": WANTED[1]}
        saved = storage.add_saved(
            SavedInput(request=SearchRequest(**{**fields, **request}), target_price=target, watch=True)
        )

        async def check(price, day=0):
            fares["now"] = price if callable(price) else lambda dep, ret: price
            return await tracker.check(saved.id, NOW + timedelta(days=day))

        return check, tracker, saved

    start.fake = fake
    return start


async def test_target_is_announced_once(track, storage):
    check, *_ = track(target=900)
    saved = await check(1000)
    assert saved.price == 1000 and not saved.confirmed and not storage.alerts()
    assert (await check(890, 1)).confirmed
    await check(890, 2)
    [alert] = storage.alerts()
    assert alert.kind == "target" and "Your target was 900" in alert.message
    await check(850, 3)
    assert len(storage.alerts()) == 2, "a better price below the target is news"


async def test_drop_and_small_changes(track, storage):
    check, *_ = track()
    await check(1000)
    await check(950, 1)
    assert not storage.alerts()
    await check(800, 2)
    assert [a.kind for a in storage.alerts()] == ["drop"]


async def test_much_cheaper_date_is_suggested(track, storage):
    check, *_ = track()
    await check(lambda dep, ret: 700 if dep == date(2027, 3, 5) else 1000)
    [alert] = storage.alerts()
    assert alert.kind == "date" and "Mar 5 to Mar 19" in alert.message and "Your dates cost 1,000" in alert.message


async def test_a_stale_calendar_price_never_alerts(track, storage, monkeypatch):
    """Seen live on BSB-HKG: the calendar said 7,271 and the cheapest real flight was 8,755."""
    check, tracker, _ = track(target=8000)
    await check(8900)
    search = tracker.providers[0].search

    async def dearer(trip, budget):
        offers = await search(trip, budget)
        for o in offers:
            o.price = 8755
        return offers

    monkeypatch.setattr(tracker.providers[0], "search", dearer)
    saved = await check(7271, 1)
    assert saved.price == 8755 and saved.confirmed and not storage.alerts()


async def test_checks_are_daily_or_weekly_and_counted(track, storage):
    _, tracker, saved = track()
    track.fake.price = lambda *a: 1000
    await tracker.check_due(NOW)
    assert len(track.fake.calls) == 1 == storage.usage(USAGE), "one request a day for dated searches"
    await tracker.check_due(NOW + timedelta(hours=20))
    assert len(track.fake.calls) == 1
    await tracker.check_due(NOW + timedelta(hours=25))
    assert len(track.fake.calls) == 2


async def test_any_dates_checks_are_weekly(track, storage):
    _, tracker, saved = track(any_dates=True)
    track.fake.price = lambda *a: 1000
    await tracker.check_due(NOW)
    assert len(track.fake.calls) == 11
    await tracker.check_due(NOW + timedelta(days=6))
    assert len(track.fake.calls) == 11


async def test_monthly_limit_and_past_dates_stop_checks(track, storage):
    check, *_ = track(overrides={"max_tracking_requests_per_month": 1})
    await check(1000)
    assert "monthly request limit" in (await check(1000, 1)).problem
    assert len(track.fake.calls) == 1
    old, *_ = track(departure_date="2026-12-01", return_date="2026-12-10")
    saved = await old(1000)
    assert not saved.watch and "passed" in saved.problem


async def test_change_made_during_a_check_is_kept(track, storage):
    check, _, saved = track()

    def price(dep, ret):
        now = storage.saved_search(saved.id)
        now.target_price, now.watch = 123, False
        storage.update_saved(now)
        return 1000

    result = await check(price)
    assert result.target_price == 123 and not result.watch and result.price == 1000


def test_deleting_removes_alerts(storage):
    saved = storage.add_saved(
        SavedInput(request=SearchRequest(origin="A" * 3, destination="BBB", departure_date="2027-03-10"))
    )
    storage.add_alert(saved.id, "drop", "x", 1)
    [alert] = storage.alerts(only_new=True)
    storage.mark_notified(alert.id)
    assert not storage.alerts(only_new=True) and storage.alerts()
    assert storage.delete_saved(saved.id) and not storage.alerts() and not storage.delete_saved(saved.id)


async def test_open_jaw_searches_are_tracked_by_one_way_fares(track, storage):
    check, *_ = track(target=900, return_from="BKK")
    saved = await check(400)
    assert saved.price == 800 and saved.confirmed and saved.return_date
    assert [a.kind for a in storage.alerts()] == ["target"]


async def test_each_deal_is_told_once_with_a_link(track, storage):
    _, tracker, saved = track(deals="country", stay_min=7, stay_max=7)
    usual = {"REC": 1000, "SSA": 700, "GRU": 410}
    track.fake.usual = lambda d: usual.get(d, 400)
    track.fake.price = lambda o, d, dep, ret: 400 if d in usual and dep.day == 20 else 800
    saved = await tracker.check(saved.id, NOW)
    assert saved.place == "Recife" and saved.price == 400 and saved.confirmed
    alerts = storage.alerts()
    assert [a.kind for a in alerts] == ["deal"] * 2, "2% below the usual price is not news"
    assert "BSB to Recife for USD 400" in alerts[1].message and "60% below" in alerts[1].message
    assert alerts[1].url.startswith("https://")
    spent = len(track.fake.calls)
    await tracker.check_due(NOW + timedelta(days=6))
    assert len(track.fake.calls) == spent, "deals are checked weekly"
    await tracker.check(saved.id, NOW)
    assert len(storage.alerts()) == 2
    assert storage.already_told(saved.id, "BSB to Recife for USD %, %", 390), "a few cents less is the same deal"
    assert not storage.already_told(saved.id, "BSB to Recife for USD %, %", 300)


async def test_no_deals_and_no_answer_raise_no_alert(track, storage):
    _, tracker, saved = track(deals="country")
    track.fake.price = lambda *a: 400
    assert (await tracker.check(saved.id, NOW)).price == 400 and not storage.alerts()
    track.fake.price = lambda *a: None
    assert (await tracker.check(saved.id, NOW)).problem and not storage.alerts()

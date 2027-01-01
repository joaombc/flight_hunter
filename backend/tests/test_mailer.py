import smtplib
from datetime import datetime, timedelta, timezone

import pytest

from flight_hunter import mailer
from flight_hunter.models import SavedInput, SearchRequest
from flight_hunter.storage import Storage
from flight_hunter.tracking import Tracker

MAIL = {"smtp_host": "mail.test", "smtp_user": "me@mail.test", "smtp_password": "secret", "email_to": "me@mail.test"}


class Server:
    """Stands in for smtplib.SMTP and keeps what happened, in order."""

    log: list = []
    refuse = None

    def __init__(self, host, port, timeout, context=None):
        self.log.append("tls" if context else "plain")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def starttls(self, context):
        assert context.check_hostname
        self.log.append("starttls")

    def login(self, user, password):
        if Server.refuse:
            raise Server.refuse
        self.log.append("login")

    def send_message(self, message):
        self.log.append(message)


@pytest.fixture
def server(monkeypatch):
    Server.log, Server.refuse = [], None
    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    return Server


@pytest.fixture
def saved(storage):
    request = SearchRequest(origin="BSB", destination="HKG", departure_date="2027-03-10")
    return storage.add_saved(SavedInput(request=request)).id


async def test_password_is_only_sent_encrypted(settings, server):
    await mailer.send(settings.model_copy(update=MAIL), "Hi", "Text")
    assert server.log[:3] == ["plain", "starttls", "login"] and server.log[3]["To"] == "me@mail.test"
    server.log.clear()
    await mailer.send(settings.model_copy(update={**MAIL, "smtp_port": 465}), "Hi", "Text")
    assert server.log[:2] == ["tls", "login"]


async def test_alerts_are_sent_once_in_one_email(settings, storage, server, saved):
    tracker = Tracker(storage, [], None, settings.model_copy(update=MAIL))
    storage.add_alert(saved, "drop", "first", 1)
    storage.add_alert(saved, "deal", "second", 1, "https://offer.test")
    await tracker.email_alerts()
    await tracker.email_alerts()
    [message] = [m for m in server.log if not isinstance(m, str)]
    assert message["Subject"] == "2 flight price alerts"
    assert "first" in message.get_content() and "second\nhttps://offer.test" in message.get_content()


async def test_failed_email_is_tried_again_without_leaking(settings, storage, server, saved, caplog):
    tracker = Tracker(storage, [], None, settings.model_copy(update=MAIL))
    storage.add_alert(saved, "drop", "first", 1)
    server.refuse = smtplib.SMTPAuthenticationError(535, b"bad secret")
    await tracker.email_alerts()
    assert "app password" in caplog.text and "secret" not in caplog.text
    server.refuse = None
    await tracker.email_alerts()
    assert server.log[-1]["Subject"] == "first"


async def test_nothing_is_sent_when_email_is_off(settings, storage, server, saved):
    storage.add_alert(saved, "drop", "first", 1)
    await Tracker(storage, [], None, settings).email_alerts()
    assert not server.log
    assert not storage.alerts_to_email(datetime.now(timezone.utc) + timedelta(minutes=1)), "old alerts stay unsent"


def test_databases_from_before_email_are_upgraded(tmp_path, saved):
    path = str(tmp_path / "old.db")
    old = Storage(path)
    old._db.execute("ALTER TABLE alerts DROP COLUMN emailed")
    old._db.execute("ALTER TABLE alerts DROP COLUMN url")
    old.close()
    upgraded = Storage(path)
    upgraded.add_alert(1, "drop", "x", 1)
    assert len(upgraded.alerts_to_email(datetime(2020, 1, 1, tzinfo=timezone.utc))) == 1
    upgraded.close()

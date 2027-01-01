import pytest

from flight_hunter.setkey import save


def test_a_setting_is_replaced_and_the_rest_is_kept(tmp_path):
    env = tmp_path / ".env"
    (tmp_path / ".env.example").write_text("# note\nIGNAV_API_KEY=\nSERPAPI_API_KEY=\n")
    save(env, "IGNAV_API_KEY", "one")
    save(env, "IGNAV_API_KEY", "two")
    save(env, "SMTP_HOST", "smtp.gmail.com")
    assert env.read_text() == "# note\nIGNAV_API_KEY=two\nSERPAPI_API_KEY=\nSMTP_HOST=smtp.gmail.com\n"
    assert env.stat().st_mode & 0o077 == 0 and len(list(tmp_path.iterdir())) == 2
    for bad in ("", "a b", "a\nX=1", "$HOME"):
        with pytest.raises(ValueError):
            save(env, "IGNAV_API_KEY", bad)

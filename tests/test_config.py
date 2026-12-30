import re
import tomllib
from pathlib import Path

import pytest

from starstrata.config import ConfigError, load_config, parse_config
from tests.conftest import TEST_CONFIG

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def _config_text() -> str:
    return TEST_CONFIG.read_text(encoding="utf-8")


def _replace(text: str, key: str, value: str) -> str:
    """把某一行 `key = ...` 的值換成 value。"""
    new, count = re.subn(rf"(?m)^{re.escape(key)} = .*$", f"{key} = {value}", text)
    assert count == 1, f"設定檔中找不到唯一的 {key}"
    return new


def _keys(path: Path) -> set[tuple[str, str]]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return {(section, key) for section, values in data.items() for key in values}


def test_repo_config_is_valid() -> None:
    """repo 的設定值可以自由修改，測試只確認讀得進來。"""
    load_config(REPO_CONFIG)
    assert _keys(REPO_CONFIG) == _keys(TEST_CONFIG)


def test_integer_multiplier_is_accepted_as_float() -> None:
    cfg = parse_config(_replace(_config_text(), "multiplier", "2"))
    assert cfg.alerts.multiplier == 2.0
    assert isinstance(cfg.alerts.multiplier, float)


def test_empty_language_list_means_overall_only() -> None:
    cfg = parse_config(_replace(_config_text(), "languages", "[]"))
    assert cfg.trending.languages == ()


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("min_stars", "true", "search.min_stars: 必須是整數"),
        ("min_stars", '"100"', "search.min_stars: 必須是整數"),
        ("min_stars", "-1", "search.min_stars: 必須是 0 以上"),
        ("limit", "1001", "search.limit: 必須是 1 到 1000"),
        ("daily_request_budget", "-1", "backfill.daily_request_budget: 必須是 0 以上"),
        ("multiplier", "0.5", "alerts.multiplier: 必須是 1.0 以上"),
        ("multiplier", "nan", "alerts.multiplier: 必須是有限的數字"),
        ("multiplier", "inf", "alerts.multiplier: 必須是有限的數字"),
        ("timezone", '"Mars/Base"', "schedule.timezone: 無效的時區"),
        ("periods", "[]", "trending.periods: 至少要有一個期間"),
        ("periods", '["daily", "yearly"]', "trending.periods: 無效的期間 yearly"),
        ("languages", '["python", "python"]', "trending.languages: 不可有重複項目"),
        ("languages", '["c/c++"]', "trending.languages: 無效的語言代碼"),
        ("languages", '[""]', "trending.languages: 必須是非空字串組成的陣列"),
        ("top_gainers", "51", "notify.top_gainers: 必須是 1 到 50"),
        ("streak_min_days", "1", "notify.streak_min_days: 必須是 2 到 365"),
        ("streak_min_days", "366", "notify.streak_min_days: 必須是 2 到 365"),
        ("site_url", '"http://example.com"', "notify.site_url: 必須是空字串或 https:// 網址"),
        ("site_url", '"https://"', "notify.site_url:"),
        ("site_url", '"https://broken host/"', "notify.site_url:"),
        ("site_url", '"https://example.test/?v=1"', "notify.site_url:"),
        ("site_url", '"https://example.test/#/tracked"', "notify.site_url:"),
        ("site_url", "1", "notify.site_url: 必須是字串"),
        ("llm_top_n", "21", "reports.llm_top_n: 必須是 0 到 20"),
        ("model", '""', "reports.model: 必須是非空字串"),
        ("provider", '"openai"', "reports.provider: 無效的值 'openai'"),
        ("model", '"../x"', "reports.model: 只能包含小寫英數字、點與連字號"),
        ("fallback_models", '["../x"]', "reports.fallback_models: 只能包含小寫英數字"),
        ("fallback_models", '["gemini-3.5-flash-lite"]', "reports.fallback_models: 不可包含"),
        ("fallback_models", '"x"', "reports.fallback_models: 必須是非空字串組成的陣列"),
        ("batch_size", "0", "translation.batch_size: 必須是 1 到 100"),
        ("request_interval_seconds", "-1", "translation.request_interval_seconds: 必須是 0.0 以上"),
        ("max_per_run", "5001", "translation.max_per_run: 必須是 0 到 5000"),
        ("trending_top", "26", "notify.trending_top: 必須是 1 到 25"),
        ("locale", '"ja"', "i18n.locale: 無效的值 'ja'，可用值為 zh-TW, en"),
        ("locale", '""', "i18n.locale: 必須是非空字串"),
        ("target", '"zh_TW"', "translation.target: 無效的語言代碼 'zh_TW'"),
        ("target", '"中文"', "translation.target: 無效的語言代碼"),
        ("target", "1", "translation.target: 必須是字串"),
    ],
)
def test_invalid_values_are_rejected(key: str, value: str, message: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(message)):
        parse_config(_replace(_config_text(), key, value))


def test_unknown_key_is_rejected() -> None:
    text = _config_text().replace("[search]\n", "[search]\nmin_star = 1\n")
    with pytest.raises(ConfigError, match=re.escape("[search]: 未知的設定 min_star")):
        parse_config(text)


def test_unknown_section_is_rejected() -> None:
    with pytest.raises(ConfigError, match="未知的區段 extra"):
        parse_config(_config_text() + "\n[extra]\nx = 1\n")


def test_missing_key_is_rejected() -> None:
    text = re.sub(r"(?m)^cooldown_days = .*\n", "", _config_text())
    with pytest.raises(ConfigError, match=re.escape("alerts.cooldown_days: 缺少此設定")):
        parse_config(text)


def test_missing_section_is_rejected() -> None:
    text = re.sub(r"(?ms)^\[backfill\]\n.*?(?=^\[|\Z)", "", _config_text())
    with pytest.raises(ConfigError, match=re.escape("[backfill]: 缺少此區段")):
        parse_config(text)


def test_section_must_be_table() -> None:
    text = re.sub(r"(?ms)^\[backfill\]\n.*?(?=^\[|\Z)", "", _config_text())
    with pytest.raises(ConfigError, match=re.escape("[backfill]: 必須是表格")):
        parse_config("backfill = 1\n" + text)


def test_malformed_toml_is_rejected() -> None:
    with pytest.raises(ConfigError, match="TOML 格式錯誤"):
        parse_config("[schedule\n")


@pytest.mark.parametrize(
    ("value", "expected"), [("", ""), ("https://example.test/site", "https://example.test/site/")]
)
def test_site_url_is_normalized(value: str, expected: str) -> None:
    cfg = parse_config(_replace(_config_text(), "site_url", f'"{value}"'))
    assert cfg.notify.site_url == expected


@pytest.mark.parametrize(
    "value",
    [
        '"http://u.example/"',
        '"https://u.example/?x=1"',
        '"https://u.example/#/a"',
        '"https://u.example/a b"',
        '"https://u.example/\\"x"',
        '"ftp://u.example/"',
        "1",
    ],
)
def test_sibling_url_must_be_https_without_query_or_fragment(value: str) -> None:
    text = re.sub(
        r"(?ms)(^\[starcore\]\n.*?^url = ).*?$", lambda m: m.group(1) + value, _config_text()
    )
    with pytest.raises(ConfigError, match=re.escape("starcore.url: ")):
        parse_config(text)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('""', ""),
        ('"https://u.example/s"', "https://u.example/s/"),
        ('" https://u.example/ "', "https://u.example/"),
    ],
)
def test_sibling_url_is_normalized(value: str, expected: str) -> None:
    text = re.sub(
        r"(?ms)(^\[starfault\]\n.*?^url = ).*?$", lambda m: m.group(1) + value, _config_text()
    )
    assert parse_config(text).starfault.url == expected


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ('["MCP"]', "topics.featured: 無效的 topic MCP"),
        ('["-mcp"]', "topics.featured: 無效的 topic -mcp"),
        ('["a b"]', "topics.featured: 無效的 topic a b"),
        ('["' + "x" * 51 + '"]', "topics.featured: 無效的 topic"),
        ('["mcp", "mcp"]', "topics.featured: 不可有重複項目"),
        (str([f"t{i}" for i in range(11)]).replace("'", '"'), "topics.featured: 最多 10 個"),
        ('"mcp"', "topics.featured: 必須是非空字串組成的陣列"),
    ],
)
def test_invalid_featured_topics_are_rejected(value: str, message: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(message)):
        parse_config(_replace(_config_text(), "featured", value))


def test_featured_topics_may_be_empty() -> None:
    assert parse_config(_replace(_config_text(), "featured", "[]")).topics.featured == ()


def test_missing_file_is_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="無法讀取設定檔"):
        load_config(tmp_path / "nope.toml")


def test_config_with_a_bom_is_accepted(tmp_path: Path) -> None:
    """Windows 的編輯器存成 UTF-8 時常在開頭加 BOM。"""
    path = tmp_path / "config.toml"
    path.write_bytes(b"\xef\xbb\xbf" + _config_text().encode())
    assert load_config(path) == parse_config(_config_text())


def test_config_in_another_encoding_is_config_error(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes("# 註解\n".encode("cp950") + _config_text().encode())
    with pytest.raises(ConfigError, match="不是 UTF-8 編碼"):
        load_config(path)


def test_fallback_models_only_for_gemini() -> None:
    text = _replace(_config_text(), "provider", '"anthropic"')
    with pytest.raises(ConfigError, match=re.escape("reports.fallback_models: 只能用於 gemini")):
        parse_config(text)
    cfg = parse_config(_replace(text, "fallback_models", "[]"))
    assert cfg.reports.models == (cfg.reports.model,)


def test_english_locale_is_accepted() -> None:
    assert parse_config(_replace(_config_text(), "locale", '"en"')).i18n.locale == "en"


@pytest.mark.parametrize("value", ['""', '"ja"', '"zh-Hant-TW"'])
def test_translation_target_values(value: str) -> None:
    cfg = parse_config(_replace(_config_text(), "target", value))
    assert cfg.translation.target == value.strip('"')

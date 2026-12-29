from unittest.mock import patch

import phonenumbers

from modules.hlr_lookup import HLRLookup
from modules.module_status import ERROR, OK


def _hlr():
    hlr = HLRLookup()
    hlr.api_key = None
    return hlr


def test_valid_number_is_ok():
    result = _hlr().validate_phone("+14155552671")
    assert result["status"] == OK
    assert result["error"] is None
    assert result["valid"] is True


def test_invalid_but_parseable_number_is_ok():
    result = _hlr().validate_phone("+1234")
    assert result["status"] == OK
    assert result["error"] is None
    assert result["valid"] is False


def test_parse_failure_is_error():
    result = _hlr().validate_phone("not a number")
    assert result["status"] == ERROR
    assert result["error"].startswith("Parse error:")
    assert result["status_reason"] == result["error"]


def test_reverse_failure_reports_safe_status_without_exception_text():
    from requests import Timeout
    with patch("modules.hlr_lookup.get_with_retry", side_effect=Timeout("private phone number")):
        result = _hlr().reverse_lookup("+12025550123")
    assert result["status"] == ERROR
    assert result["status_reason"] == "Reverse lookup unavailable (timeout)."
    assert "private" not in str(result)


def test_reverse_quota_is_separate_from_a_general_error():
    with patch("modules.hlr_lookup.get_with_retry") as request:
        request.return_value.status_code = 429
        result = _hlr().reverse_lookup("+12025550123")
    assert result["status"] == "rate_limited"
    assert "HTTP 429" in result["status_reason"]


def test_unexpected_exception_is_error():
    hlr = _hlr()
    with patch.object(phonenumbers, "is_valid_number", side_effect=RuntimeError("boom")):
        result = hlr.validate_phone("+14155552671")
    assert result["status"] == ERROR
    assert result["error"] == "boom"

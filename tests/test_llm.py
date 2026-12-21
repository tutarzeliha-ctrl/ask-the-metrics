"""Offline: rate limits (429) and invalid JSON (400) are retried, not fatal to an eval run."""
from unittest import mock

import groq
import httpx
import pytest

from ask import llm
from ask.catalog import Catalog

CATALOG = Catalog(metrics={"net_revenue": ""}, dimensions={},
                  time_dimensions=["metric_time__year"])


def rate_limit(headers):
    request = httpx.Request("POST", "https://api.groq.com")
    return groq.RateLimitError("429", body=None,
                               response=httpx.Response(429, headers=headers, request=request))


def test_rate_limit_is_retried_with_the_server_delay():
    ok = mock.Mock()
    ok.choices = [mock.Mock(message=mock.Mock(content='{"answerable": false}'))]
    client = mock.Mock()
    client.chat.completions.create.side_effect = [rate_limit({"retry-after": "1.7"}),
                                                  rate_limit({}), ok]
    with mock.patch.object(llm, "Groq", return_value=client), \
         mock.patch.object(llm.time, "sleep") as sleep, \
         mock.patch.dict("os.environ", {"GROQ_API_KEY": "test", "GROQ_MODEL": "m"}):
        assert llm.ask_model("q", CATALOG, "2026-12-09") == {"answerable": False}
    assert [c.args[0] for c in sleep.call_args_list] == [2.2, 4.0]


# --- invalid JSON (Groq 400 json_validate_failed) is retried, then reported

def json_failure():
    request = httpx.Request("POST", "https://api.groq.com")
    body = {"error": {"message": "Failed to validate JSON.", "type": "invalid_request_error",
                      "code": "json_validate_failed", "failed_generation": ""}}
    return groq.BadRequestError("400", body=body,
                                response=httpx.Response(400, request=request))


def ok_reply():
    ok = mock.Mock()
    ok.choices = [mock.Mock(message=mock.Mock(content='{"answerable": false}'))]
    return ok


def run_with(side_effect, **kwargs):
    client = mock.Mock()
    client.chat.completions.create.side_effect = side_effect
    with mock.patch.object(llm, "Groq", return_value=client), \
         mock.patch.object(llm.time, "sleep"), \
         mock.patch.dict("os.environ", {"GROQ_API_KEY": "test", "GROQ_MODEL": "m"}):
        return llm.ask_model("q", CATALOG, "2026-12-09", **kwargs)


def test_invalid_json_is_retried_and_counted():
    retries = []
    assert run_with([json_failure(), ok_reply()], json_retries=retries) == {"answerable": False}
    assert retries == ["json_validate_failed"]


def test_invalid_json_every_time_is_a_model_output_error():
    with pytest.raises(llm.ModelOutputError):
        run_with([json_failure()] * llm.JSON_ATTEMPTS)


def test_other_bad_requests_are_not_retried():
    request = httpx.Request("POST", "https://api.groq.com")
    other = groq.BadRequestError("400", body={"error": {"code": "model_not_found"}},
                                 response=httpx.Response(400, request=request))
    with pytest.raises(groq.BadRequestError):
        run_with([other, ok_reply()])


# --- an empty reply (message.content is None or "") is retried like invalid JSON

def empty_reply(content=None):
    empty = mock.Mock()
    empty.choices = [mock.Mock(message=mock.Mock(content=content))]
    return empty


@pytest.mark.parametrize("content", [None, ""])
def test_empty_reply_is_retried_and_counted(content):
    retries = []
    assert run_with([empty_reply(content), ok_reply()], json_retries=retries) == {
        "answerable": False}
    assert retries == ["empty_content"]


def test_empty_reply_every_time_is_a_model_output_error():
    with pytest.raises(llm.ModelOutputError):
        run_with([empty_reply()] * llm.JSON_ATTEMPTS)


def test_empty_and_invalid_json_share_one_attempt_budget():
    retries = []
    with pytest.raises(llm.ModelOutputError):
        run_with([empty_reply(), json_failure(), empty_reply()], json_retries=retries)
    assert retries == ["empty_content", "json_validate_failed"]


# --- tokens and seconds are recorded for every reply the API returned

def reply_with_usage(content, prompt_tokens, completion_tokens):
    r = mock.Mock()
    r.choices = [mock.Mock(message=mock.Mock(content=content))]
    r.usage = mock.Mock(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
    return r


def test_usage_is_recorded_for_each_reply_including_retries():
    calls = []
    run_with([reply_with_usage("", 2000, 5), reply_with_usage('{"answerable": false}', 2000, 40)],
             usage=calls)
    assert [(c["prompt_tokens"], c["completion_tokens"]) for c in calls] == [(2000, 5), (2000, 40)]
    assert all(c["seconds"] >= 0 for c in calls)


def test_no_usage_list_means_nothing_is_recorded():
    assert run_with([ok_reply()]) == {"answerable": False}

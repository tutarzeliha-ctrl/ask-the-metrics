"""Offline: a rate-limited call (HTTP 429) is retried, not fatal to an eval run."""
from unittest import mock

import groq
import httpx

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

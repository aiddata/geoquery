import json
import stat
import time

import pytest
import responses
from responses import matchers

from geoquery_client import (
    ApiError,
    GeoQuery,
    GeoQueryError,
    LoginError,
    LoginRequired,
    NotFound,
    RateLimited,
    RequestFailed,
    Unsupported,
    viz,
)

SERVER = "https://gq.test"
API = f"{SERVER}/api/public/v1/"
OAUTH = f"{SERVER}/api/idp/identity/o/api/"
TOKEN = {"access_token": "new", "refresh_token": "r2", "expires_in": 3600}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    for name in ("GEOQUERY_API_KEY", "GEOQUERY_TOKEN", "GEOQUERY_URL"):
        monkeypatch.delenv(name, raising=False)
    return waits


@pytest.fixture
def web():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.get(
            f"{SERVER}/api/idp/.well-known/openid-configuration",
            json={
                "device_authorization_endpoint": f"{OAUTH}device/code",
                "token_endpoint": f"{OAUTH}token",
                "revocation_endpoint": f"{OAUTH}revoke",
            },
        )
        yield mock


@pytest.fixture
def gq(tmp_path):
    return GeoQuery(SERVER, credentials=tmp_path / "geoquery" / "credentials.json")


def saved(gq, **changes):
    tokens = {"access_token": "old", "refresh_token": "r1", "expires_at": time.time() + 3600}
    gq._session.store.save(SERVER, {**tokens, **changes})


def dataset(name, title, description="", tags=()):
    return {
        "name": name, "title": title, "description": description, "tags": list(tags), "type": "raster",
        "source_name": "X", "license": "CC0-1.0",
        "temporal_start": "2000-01-01T00:00:00Z", "temporal_end": None,
    }


def request_info(status="completed", **changes):
    return {
        "id": "abc", "name": "Mine", "status": status, "finished": status in ("completed", "error"),
        "tasks_done": 1, "task_count": 2, "page_url": f"{SERVER}/requests/abc",
        "download_url": "https://files.test/abc.zip", "features_url": None, **changes,
    }


# ── Searching ────────────────────────────────────────────────────────────────


def test_search_datasets_needs_every_word_and_ranks_titles_first(web, gq):
    web.get(f"{API}datasets/", json=[
        dataset("a", "Slope", "derived from land elevation cover"),
        dataset("b", "Land cover"),
        dataset("c", "Land use"),
    ])
    found = gq.search_datasets("land cover")
    assert list(found["name"]) == ["b", "a"]
    assert found["start"][0] == "2000"
    assert list(gq.search_datasets("nothing").columns) == list(found.columns)


# ── Errors ───────────────────────────────────────────────────────────────────


def test_an_endpoint_the_server_lacks_is_unlike_a_name_it_lacks(web, gq):
    web.get(f"{API}available/", status=404, body="<h1>Not Found</h1>")
    web.get(f"{API}datasets/x/", status=404, json={"error": {"code": 404, "message": "No Dataset"}})
    with pytest.raises(Unsupported):
        gq.available("b")
    with pytest.raises(NotFound, match="No Dataset"):
        gq.dataset("x")


def test_field_errors_are_readable(web, gq):
    web.get(f"{API}data/", status=400, json={"error": {"code": 400, "message": {"years": ["Not a number."]}}})
    with pytest.raises(ApiError, match="years: Not a number."):
        gq.data("b", "d")


def test_short_rate_limits_are_waited_out_and_long_ones_raised(web, gq, no_waiting):
    web.get(f"{API}me/", status=429, headers={"Retry-After": "7"}, json={})
    web.get(f"{API}me/", json={"username": "ana"})
    assert gq.me() == {"username": "ana"}
    assert no_waiting == [7]
    web.get(f"{API}datasets/", status=429, headers={"Retry-After": "1800"}, json={})
    with pytest.raises(RateLimited) as error:
        gq.search_datasets()
    assert error.value.retry_after == 1800


def test_reads_are_retried_but_a_submission_never_is(web, gq):
    web.get(f"{API}me/", status=502)
    web.get(f"{API}me/", json={"username": "ana"})
    assert gq.me()
    submission = web.post(f"{API}requests/", status=502)
    with pytest.raises(ApiError):
        gq.submit("x", "b", "d")
    assert submission.call_count == 1


def test_plain_http_is_refused_except_on_this_computer(tmp_path):
    with pytest.raises(ValueError):
        GeoQuery("http://gq.test")
    assert GeoQuery("http://localhost:8000").server == "http://localhost:8000"


# ── Signing in ───────────────────────────────────────────────────────────────


def device(web):
    web.post(f"{OAUTH}device/code", json={
        "device_code": "dc", "user_code": "AB-CD", "interval": 5, "expires_in": 300,
        "verification_uri": f"{SERVER}/device",
    })


def test_login_polls_until_approved_and_is_remembered(web, gq, capsys, no_waiting):
    device(web)
    web.post(f"{OAUTH}token", status=400, json={"error": "authorization_pending"})
    web.post(f"{OAUTH}token", status=400, json={"error": "slow_down"})
    web.post(f"{OAUTH}token", json=TOKEN)
    web.get(f"{API}me/", json={"username": "ana", "email": "ana@x.test"},
            match=[matchers.header_matcher({"Authorization": "Bearer new"})])
    gq.login(open_browser=False)
    assert "AB-CD" in capsys.readouterr().out
    assert no_waiting == [5, 5, 10]
    path = gq._session.store.path
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert GeoQuery(SERVER, credentials=path).me()["username"] == "ana"


def test_a_declined_login_says_so(web, gq):
    device(web)
    web.post(f"{OAUTH}token", status=400, json={"error": "access_denied"})
    with pytest.raises(LoginError, match="declined"):
        gq.login(open_browser=False)
    assert not gq._session.signed_in


@pytest.mark.parametrize("status,error", [(401, "invalid_client"), (400, "invalid_request")])
def test_a_server_without_the_client_says_so(web, gq, status, error):
    web.post(f"{OAUTH}device/code", status=status, json={"error": error})
    with pytest.raises(LoginError, match="yet"):
        gq.login(open_browser=False)


def test_tokens_only_go_to_the_server_asked_for(gq):
    with responses.RequestsMock() as mock:
        mock.get(f"{SERVER}/api/idp/.well-known/openid-configuration",
                 json={"device_authorization_endpoint": "https://elsewhere.test/code"})
        with pytest.raises(LoginError, match="another address"):
            gq.login(open_browser=False)


@pytest.mark.parametrize("expired", [True, False])
def test_an_expired_or_refused_token_is_renewed(web, gq, expired):
    saved(gq, expires_at=time.time() + (-1 if expired else 3600))
    web.get(f"{API}me/", status=401, json={}, match=[matchers.header_matcher({"Authorization": "Bearer old"})])
    web.get(f"{API}me/", json={"username": "ana"},
            match=[matchers.header_matcher({"Authorization": "Bearer new"})])
    web.post(f"{OAUTH}token", json=TOKEN)
    assert gq.me()["username"] == "ana"
    assert gq._session.store.load(SERVER)["refresh_token"] == "r2"


def test_a_refresh_token_another_process_used_first(web, gq):
    saved(gq, expires_at=0)

    def lost_the_race(request):
        saved(gq, access_token="theirs", refresh_token="r9")
        return 400, {}, json.dumps({"error": "invalid_grant"})

    web.add_callback(responses.POST, f"{OAUTH}token", lost_the_race)
    assert gq._session.token() == "theirs"


def test_a_dead_sign_in_is_forgotten_but_a_server_error_does_not_lose_it(web, gq):
    saved(gq, expires_at=0)
    web.post(f"{OAUTH}token", status=503)
    with pytest.raises(LoginError):
        gq._session.token()
    assert gq._session.signed_in
    web.replace(responses.POST, f"{OAUTH}token", status=400, json={"error": "invalid_grant"})
    with pytest.raises(LoginRequired):
        gq._session.token()
    assert not gq._session.signed_in


# ── API keys ─────────────────────────────────────────────────────────────────


def with_key(key):
    return [matchers.header_matcher({"Authorization": f"Api-Key {key}"})]


def test_an_api_key_is_used_instead_of_the_saved_sign_in(web, gq, monkeypatch, capsys):
    saved(gq)
    path = gq._session.store.path
    web.get(f"{API}me/", json={"username": "ana", "email": "ana@x.test"}, match=with_key("gqk_a"))
    given = GeoQuery(SERVER, api_key="gqk_a", credentials=path)
    assert given.me()["username"] == "ana"
    assert "gqk_a" not in repr(given)
    monkeypatch.setenv("GEOQUERY_API_KEY", "gqk_a\n")
    # login() in a shared notebook does no harm when it runs with a key
    GeoQuery(SERVER, credentials=path).login()
    assert "with your API key as ana@x.test" in capsys.readouterr().out
    with pytest.raises(ValueError):
        GeoQuery(SERVER, api_key="a", token="b")


def test_a_token_given_in_code_beats_a_key_in_the_environment(web, monkeypatch):
    monkeypatch.setenv("GEOQUERY_API_KEY", "gqk_a")
    call = web.get(f"{API}me/", json={})
    GeoQuery(SERVER, token="t").me()
    assert call.calls[0].request.headers["Authorization"] == "Bearer t"


def test_a_refused_key_says_so_and_is_not_retried(web):
    call = web.get(f"{API}me/", status=401,
                   json={"error": {"code": 401, "message": "Invalid, expired or revoked API key."}})
    with pytest.raises(LoginRequired, match="refused your API key: Invalid, expired"):
        GeoQuery(SERVER, api_key="gqk_a").me()
    assert call.call_count == 1


# ── Requests ─────────────────────────────────────────────────────────────────


def test_dataset_specs(web, gq):
    call = web.post(f"{API}requests/preview/", json={
        "feature_count": 2, "task_count": 4, "tasks_done": 3, "warnings": [], "max_tasks": 10,
        "can_submit": True, "datasets": [],
    })
    preview = gq.preview("b", ["d", {"name": "e", "years": 2015, "extract_types": "mean"}], [1])
    assert preview.can_submit and "75%" in repr(preview)
    assert json.loads(call.calls[0].request.body) == {
        "boundaries": ["b"], "feature_ids": [1],
        "datasets": [{"name": "d"}, {"name": "e", "years": [2015], "extract_types": ["mean"]}],
    }
    with pytest.raises(ValueError, match="year"):
        gq.preview("b", {"name": "d", "year": 2015})
    with pytest.raises(GeoQueryError, match="empty"):
        gq.preview("b", "d", [])


def test_wait(web, gq):
    web.get(f"{API}requests/abc/", json=request_info("processing"))
    web.get(f"{API}requests/abc/", json=request_info("processing"))
    web.get(f"{API}requests/abc/", json=request_info())
    assert gq.request("abc").wait(quiet=True).status == "completed"
    web.replace(responses.GET, f"{API}requests/abc/", json=request_info("error"))
    with pytest.raises(RequestFailed):
        gq.request("abc").wait(quiet=True)


def test_download_sends_no_token_and_leaves_no_partial_file(web, gq, tmp_path):
    saved(gq)
    web.get(f"{API}requests/abc/", json=request_info())
    file = web.get("https://files.test/abc.zip", body=b"zip")
    path = gq.request("abc").download(tmp_path / "out")
    assert path.read_bytes() == b"zip" and [p.name for p in path.parent.iterdir()] == ["abc.zip"]
    assert "Authorization" not in file.calls[0].request.headers
    with pytest.raises(GeoQueryError, match="no such file"):
        gq.request("abc").download(tmp_path, boundaries=True)


def test_an_unfinished_request_cannot_be_downloaded(web, gq):
    web.get(f"{API}requests/abc/", json=request_info("queued"))
    with pytest.raises(GeoQueryError, match="queued"):
        gq.request("abc").download()


# ── Values and charts ────────────────────────────────────────────────────────

COLUMN = {"name": "lc_2015.mean", "dataset_title": "Land cover", "label": "Average", "unit": "class", "year": 2015}


def geo(web, values):
    web.get(f"{API}data/", json={
        "columns": [COLUMN], "attribution": {"text": "Data: X"},
        "features": [
            {"type": "Feature", "properties": {"feature_id": i, "name": f"P{i}", "boundary": "b", COLUMN["name"]: v},
             "geometry": {"type": "Polygon", "coordinates": [[[i, 0], [i + 1, 0], [i + 1, 1], [i, 0]]]}}
            for i, v in enumerate(values)
        ],
    })


@pytest.fixture
def axes():
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    yield
    matplotlib.pyplot.close("all")


@pytest.mark.parametrize("values,labels", [
    ([1, 2, 3, 4, 5, None], 6), ([3, 3, 3], 1), ([None, None], 1), ([7], 1),
])
def test_map_classes(web, gq, axes, values, labels):
    geo(web, values)
    gdf = gq.data("b", "d", geometry=True)
    assert gdf.crs == 4326
    ax = viz.map(gdf)
    assert ax.get_title(loc="left") == "Land cover, Average, 2015"
    assert len(ax.get_legend().get_texts()) == labels


def test_map_puts_each_value_in_the_class_its_legend_names(web, gq, axes):
    geo(web, [0, 10, 20, 30, 40])
    ax = viz.map(gq.data("b", "d", geometry=True), classes=2)
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["0 to 20", "20 to 40"]
    assert [len(c.get_paths()) for c in ax.collections] == [2, 3]


def test_trend(web, gq, axes):
    rows = [
        {"feature_id": f, "name": "Same", "boundary": "b", "column": f"d_{y}.mean", "series": "D mean",
         "year": y, "value": f * y}
        for f in (1, 2) for y in (2001, 2000)
    ]
    web.get(f"{API}data/", json={"columns": [], "rows": rows, "attribution": {"text": "Data: X"}})
    df = gq.data("b", "d", shape="long")
    ax = viz.trend(df)
    # Two districts with one name stay two lines, each in year order
    assert [list(line.get_xdata()) for line in ax.get_lines()] == [[2000, 2001]] * 2
    with pytest.raises(ValueError, match="Nowhere"):
        viz.trend(df, "Nowhere")

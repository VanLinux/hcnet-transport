import io
import json
from urllib.error import HTTPError, URLError

import pytest

from hcnet.updates import RELEASES, ConnectionError, UpdateError, fetch_latest, version_tuple


def release(version, *, prerelease=False, draft=False, valid=True):
    tag = f"v{version}"
    name = f"HCNet_Transport_{version}_Windows11_x64.exe"
    return {
        "tag_name": tag, "draft": draft, "prerelease": prerelease,
        "assets": [{
            "name": name if valid else "source.zip", "state": "uploaded", "size": 200,
            "browser_download_url": f"{RELEASES}/download/{tag}/{name}",
        }],
    }


def responses(*pages):
    pages = iter(pages)

    def opener(request, timeout):
        assert request.full_url.startswith("https://api.github.com/")
        assert 0 < timeout <= 5
        return io.BytesIO(json.dumps(next(pages)).encode())

    return opener


def test_latest_numeric_and_paginated():
    first = [release("3.7.9"), release("99.0.0", prerelease=True),
             release("98.0.0", valid=False), release("97.0.0", draft=True)]
    first += [release("3.6.0")] * (100 - len(first))
    found = fetch_latest(opener=responses(first, [release("3.7.10")]))
    assert found.version > version_tuple("3.7.9")
    assert found.label == "3.7.10"
    assert found.url == f"{RELEASES}/tag/v3.7.10"


@pytest.mark.parametrize("data", [[], {}, [None], [release("3.7.1", valid=False)]])
def test_unverifiable_releases(data):
    with pytest.raises(UpdateError):
        fetch_latest(opener=responses(data))


@pytest.mark.parametrize("error, expected", [
    (URLError("sin conexión"), ConnectionError),
    (TimeoutError(), ConnectionError),
    (HTTPError("https://api.github.com", 403, "limit", {}, None), UpdateError),
])
def test_network_errors(error, expected):
    def opener(*args, **kwargs):
        raise error

    with pytest.raises(expected):
        fetch_latest(opener=opener)


def test_partial_response_is_not_success():
    def opener(request, timeout):
        if "page=2" in request.full_url:
            raise URLError("sin conexión")
        return io.BytesIO(json.dumps([release("3.7.1")] * 100).encode())

    # Check an error on the second page even after a valid candidate.
    with pytest.raises(ConnectionError):
        fetch_latest(opener=opener)

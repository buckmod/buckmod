"""HTTP requests shared by registry discovery and release verification."""

from urllib.request import Request, urlopen


USER_AGENT = "Buckmod/1 (registry client)"


def open_registry(url, timeout):
    request = Request(url, headers={"User-Agent": USER_AGENT})
    return urlopen(request, timeout=timeout)

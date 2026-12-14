"""Wishlist link previews: read a product page's name, picture and price.

The server fetches pages on the user's behalf, so it only talks to public
internet addresses (never the cloud machine's own network), only over
http(s), with a short timeout and a size cap.
"""

import ipaddress
import json
import re
import socket
import ssl
import urllib.request
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import certifi

_SSL = ssl.create_default_context(cafile=certifi.where())
MAX_BYTES = 1_500_000
TIMEOUT = 8
UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")


class PreviewError(Exception):
    pass


def clean_url(url: str) -> str:
    """The URL if it is a plain http(s) link, else raise ValueError."""
    url = (url or "").strip()
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Links must start with http:// or https://")
    return url


def _check_public(url: str) -> None:
    host = urlparse(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise PreviewError("Couldn't find that website")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise PreviewError("That address isn't a public website")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        clean_url(newurl)
        _check_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_SSL), _SafeRedirect)


def _fetch(url: str) -> tuple[str, str]:
    _check_public(url)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html", "Accept-Language": "en-US,en", "Accept-Encoding": "identity",
    })
    try:
        with _opener.open(req, timeout=TIMEOUT) as res:
            if "html" not in res.headers.get("Content-Type", "html"):
                raise PreviewError("That link isn't a web page")
            body = res.read(MAX_BYTES)
            charset = res.headers.get_content_charset() or "utf-8"
            return res.geturl(), body.decode(charset, errors="replace")
    except PreviewError:
        raise
    except Exception as e:  # network errors, HTTP 403/503 from shops that block bots, ...
        raise PreviewError(f"The shop didn't share its page ({type(e).__name__})")


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self.ld: list[str] = []
        self._in = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "title":
            self._in = "title"
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in = "ld"
            self.ld.append("")

    def handle_endtag(self, tag):
        if tag in ("title", "script"):
            self._in = None

    def handle_data(self, data):
        if self._in == "title" and len(self.title) < 300:
            self.title += data
        elif self._in == "ld":
            self.ld[-1] += data


def _price(text) -> float | None:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(text or ""))
    if not m:
        return None
    try:
        v = round(float(m.group().replace(",", "")), 2)
    except ValueError:
        return None
    return v if 0 < v < 1_000_000 else None


def _ld_product(data):
    """Find a Product (with offers) anywhere in a JSON-LD blob."""
    if isinstance(data, list):
        for d in data:
            if (r := _ld_product(d)):
                return r
    elif isinstance(data, dict):
        t = data.get("@type")
        if t == "Product" or (isinstance(t, list) and "Product" in t):
            return data
        for k in ("@graph", "mainEntity", "itemListElement"):
            if k in data and (r := _ld_product(data[k])):
                return r
    return None


def _ld_price(offers) -> float | None:
    if isinstance(offers, list):
        offers = offers[0] if offers else None
    if not isinstance(offers, dict):
        return None
    for k in ("price", "lowPrice"):
        if (p := _price(offers.get(k))):
            return p
    spec = offers.get("priceSpecification")
    if isinstance(spec, list):
        spec = spec[0] if spec else None
    return _price(spec.get("price")) if isinstance(spec, dict) else None


def _is_amazon(url: str) -> bool:
    h = urlparse(url).hostname or ""
    return h == "amazon.com" or h.endswith(".amazon.com")


def _tidy_name(name: str, url: str) -> str:
    """Drop the shop's own name from a page title: "Amazon.com: X : Electronics", "X | UNIQLO US"."""
    if _is_amazon(url):
        name = re.sub(r"^Amazon\.com\s*:\s*", "", name)
        name = re.sub(r"\s+:\s+[^:]{2,40}$", "", name)
    host = (urlparse(url).hostname or "").removeprefix("www.")
    brand = host.split(".")[0].lower()
    parts = re.split(r"\s+[|\u2013\u2014-]\s+", name)
    if len(parts) > 1 and brand and brand in re.sub(r"\W", "", parts[-1].lower()):
        name = name[: name.rfind(parts[-1])].rstrip(" |-\u2013\u2014")
    return re.sub(r"^Buy\s+(?=\S)", "", name)


def preview(url: str) -> dict:
    url = clean_url(url)
    final, html = _fetch(url)
    p = _Meta()
    try:
        p.feed(html)
    except Exception:
        pass
    m = p.meta

    product = None
    for blob in p.ld:
        try:
            if (product := _ld_product(json.loads(blob))):
                break
        except ValueError:
            continue

    name = (m.get("og:title") or m.get("twitter:title") or (product or {}).get("name") or p.title or "")
    name = _tidy_name(re.sub(r"\s+", " ", unescape(str(name))).strip(), final)[:200]

    image = m.get("og:image") or m.get("og:image:url") or m.get("twitter:image") or ""
    if not image and product:
        img = product.get("image")
        image = (img[0] if isinstance(img, list) and img else img) or ""
        if isinstance(image, dict):
            image = image.get("url", "")
    image = urljoin(final, str(image)) if image else ""
    if not image and _is_amazon(final):
        # Amazon has no og:image; its first catalog picture is the product.
        m_img = re.search(r'https://m\.media-amazon\.com/images/I/[\w+%-]+\._AC_[^"\s]*?\.jpg', html)
        image = m_img.group() if m_img else ""
    if urlparse(image).scheme not in ("http", "https"):
        image = ""

    price = (_price(m.get("product:price:amount")) or _price(m.get("og:price:amount"))
             or _price(m.get("price")) or (_ld_price(product.get("offers")) if product else None))

    return {"name": name or None, "image": image or None, "price": price}

#!/usr/bin/env python3
"""Local Bandcamp page resolver and audio downloader."""

import argparse
import json
import re
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(__file__).resolve().parent
PAGE_DOMAINS = ("bandcamp.com",)
MEDIA_DOMAINS = ("bandcamp.com", "bcbits.com")
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 64 * 1024
USER_AGENT = "BandcampOwnerBackup/1.0 (local archive)"


class RequestError(Exception):
    pass


def validate_remote_url(value, allowed_domains):
    parsed = urlsplit(value)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or not any(hostname == domain or hostname.endswith("." + domain) for domain in allowed_domains)
    ):
        raise RequestError("Only HTTPS URLs on Bandcamp or its audio CDN are allowed.")
    return value


def upgrade_to_https(value, allowed_domains):
    parsed = urlsplit(value)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if (
        parsed.scheme == "http"
        and parsed.username is None
        and parsed.password is None
        and parsed.port in (None, 80)
        and any(hostname == domain or hostname.endswith("." + domain) for domain in allowed_domains)
    ):
        return urlunsplit(("https", hostname, parsed.path, parsed.query, parsed.fragment))
    return value


class RestrictedRedirectHandler(HTTPRedirectHandler):
    def __init__(self, allowed_domains):
        super().__init__()
        self.allowed_domains = allowed_domains

    def redirect_request(self, request, response, code, message, headers, new_url):
        validate_remote_url(new_url, self.allowed_domains)
        return super().redirect_request(request, response, code, message, headers, new_url)


def _opener(allowed_domains):
    return build_opener(RestrictedRedirectHandler(allowed_domains))


def _fetch_bytes(url, allowed_domains, limit):
    validate_remote_url(url, allowed_domains)
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    with _opener(allowed_domains).open(request, timeout=30) as response:
        validate_remote_url(response.geturl(), allowed_domains)
        body = response.read(limit + 1)
        if len(body) > limit:
            raise RequestError("The remote response is larger than the allowed limit.")
        return body, response.headers


class TralbumParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.value = None

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "data-tralbum" and value:
                self.value = value
                return


def parse_tralbum(page):
    parser = TralbumParser()
    parser.feed(page)
    if not parser.value:
        raise RequestError("This page does not expose Bandcamp track data.")
    try:
        data = json.loads(parser.value)
    except json.JSONDecodeError as error:
        raise RequestError("Bandcamp returned malformed track data.") from error
    if not isinstance(data, dict):
        raise RequestError("Bandcamp returned an unexpected track-data format.")
    return data


def resolve_bandcamp_page(page_url):
    page_url = upgrade_to_https(page_url, PAGE_DOMAINS)
    validate_remote_url(page_url, PAGE_DOMAINS)
    page_bytes, _ = _fetch_bytes(page_url, PAGE_DOMAINS, MAX_PAGE_BYTES)
    page = page_bytes.decode("utf-8", errors="replace")
    tralbum = parse_tralbum(page)
    current = tralbum.get("current") or {}
    if not isinstance(current, dict):
        current = {}
    artist = str(tralbum.get("artist") or current.get("artist") or "")
    album = str(current.get("title") or tralbum.get("album_title") or "")
    raw_tracks = tralbum.get("trackinfo")
    if not isinstance(raw_tracks, list) or not raw_tracks:
        raise RequestError("No tracks were found on this Bandcamp page.")

    tracks = []
    for index, raw_track in enumerate(raw_tracks, start=1):
        if not isinstance(raw_track, dict):
            continue
        title = str(raw_track.get("title") or f"Track {index}")
        formats = []
        files = raw_track.get("file")
        if isinstance(files, dict):
            for format_id, format_url in files.items():
                if not isinstance(format_id, str) or not isinstance(format_url, str):
                    continue
                match = re.fullmatch(r"([a-zA-Z0-9]+)-([0-9]+)", format_id)
                if not match:
                    continue
                media_url = upgrade_to_https(urljoin(page_url, format_url), MEDIA_DOMAINS)
                try:
                    validate_remote_url(media_url, MEDIA_DOMAINS)
                except RequestError:
                    continue
                formats.append({
                    "formatId": format_id,
                    "extension": match.group(1).lower(),
                    "bitrate": int(match.group(2)),
                    "url": media_url,
                })
        formats.sort(key=lambda item: (item["bitrate"], item["extension"] == "flac"), reverse=True)
        tracks.append({
            "id": str(raw_track.get("track_id") or raw_track.get("id") or index),
            "title": title,
            "artist": artist,
            "album": album,
            "duration": raw_track.get("duration"),
            "formats": formats,
        })

    if not tracks:
        raise RequestError("No usable tracks were found on this Bandcamp page.")
    return {"artist": artist, "album": album, "pageUrl": page_url, "tracks": tracks}


def _safe_filename(value):
    value = value.replace("\\", "_").replace("/", "_")
    value = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", value).strip(" .")
    return value[:180] or "bandcamp-track"


class BackupHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self'; style-src 'self'; script-src 'self'; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        super().end_headers()

    def _send_json(self, status_code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _origin_is_local(self):
        origin = self.headers.get("Origin")
        return origin is None or origin == f"http://{self.headers.get('Host', '')}"

    def do_POST(self):
        if urlsplit(self.path).path != "/api/resolve":
            self.send_error(404)
            return
        if not self._origin_is_local():
            self._send_json(403, {"error": "Cross-origin requests are not allowed."})
            return
        if self.headers.get_content_type() != "application/json":
            self._send_json(415, {"error": "Send the Bandcamp URL as JSON."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_REQUEST_BYTES:
            self._send_json(413, {"error": "The request body is empty or too large."})
            return
        try:
            payload = json.loads(self.rfile.read(length))
            page_url = payload.get("url") if isinstance(payload, dict) else None
            if not isinstance(page_url, str):
                raise RequestError("Enter a Bandcamp track or album URL.")
            self._send_json(200, resolve_bandcamp_page(page_url))
        except (json.JSONDecodeError, RequestError, HTTPError, URLError, TimeoutError, ValueError) as error:
            self._send_json(400, {"error": str(error) or "The Bandcamp page could not be read."})

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path != "/api/download":
            return super().do_GET()
        if not self._origin_is_local():
            self._send_json(403, {"error": "Cross-origin requests are not allowed."})
            return
        params = parse_qs(parsed.query)
        media_url = params.get("url", [""])[0]
        filename = _safe_filename(params.get("filename", ["bandcamp-track"])[0])
        headers_sent = False
        try:
            validate_remote_url(media_url, MEDIA_DOMAINS)
            request = Request(media_url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
            with _opener(MEDIA_DOMAINS).open(request, timeout=30) as response:
                validate_remote_url(response.geturl(), MEDIA_DOMAINS)
                content_type = response.headers.get_content_type()
                if not (content_type.startswith("audio/") or content_type == "application/octet-stream"):
                    raise RequestError("The Bandcamp media endpoint did not return an audio file.")
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(filename)}")
                self.send_header("Cache-Control", "no-store")
                content_length = response.headers.get("Content-Length")
                if content_length:
                    self.send_header("Content-Length", content_length)
                self.end_headers()
                headers_sent = True
                while chunk := response.read(64 * 1024):
                    self.wfile.write(chunk)
        except (RequestError, HTTPError, URLError, TimeoutError, ValueError, OSError) as error:
            if headers_sent:
                self.log_error("Audio stream interrupted: %s", error)
            else:
                try:
                    self._send_json(400, {"error": str(error) or "The audio file could not be downloaded."})
                except (BrokenPipeError, ConnectionResetError):
                    pass


def main():
    parser = argparse.ArgumentParser(description="Run the local Bandcamp Owner Backup app.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), BackupHandler)
    print(f"Bandcamp Owner Backup is available at http://127.0.0.1:{args.port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Local Bandcamp page resolver and audio downloader."""

import argparse
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
PAGE_DOMAINS = ("bandcamp.com",)
MEDIA_DOMAINS = ("bandcamp.com", "bcbits.com")
MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 64 * 1024
USER_AGENT = "BandcampFLACDownloader/1.0 (local archive)"
LOSSLESS_EXTENSIONS = {"flac", "wav", "aiff", "aif", "alac", "m4a"}
DOWNLOAD_TOKEN_TTL = 15 * 60
APP_DIRECTORY_NAME = "BandcampLosslessDownloader"
DOWNLOADS = {}
DOWNLOADS_LOCK = threading.Lock()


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


class DataAttributeParser(HTMLParser):
    def __init__(self, attribute):
        super().__init__(convert_charrefs=True)
        self.attribute = attribute
        self.value = None

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == self.attribute and value:
                self.value = value
                return


def parse_data_attribute(page, attribute):
    parser = DataAttributeParser(f"data-{attribute}")
    parser.feed(page)
    if not parser.value:
        raise RequestError(f"This page does not expose Bandcamp {attribute} data.")
    try:
        data = json.loads(parser.value)
    except json.JSONDecodeError as error:
        raise RequestError(f"Bandcamp returned malformed {attribute} data.") from error
    if not isinstance(data, dict):
        raise RequestError(f"Bandcamp returned an unexpected {attribute} data format.")
    return data


def parse_tralbum(page):
    return parse_data_attribute(page, "tralbum")


def _read_tralbum(page_url):
    page_url = upgrade_to_https(page_url, PAGE_DOMAINS)
    validate_remote_url(page_url, PAGE_DOMAINS)
    page_bytes, _ = _fetch_bytes(page_url, PAGE_DOMAINS, MAX_PAGE_BYTES)
    page = page_bytes.decode("utf-8", errors="replace")
    return page_url, parse_tralbum(page)


def _read_json(url, allowed_domains):
    body, _ = _fetch_bytes(url, allowed_domains, MAX_PAGE_BYTES)
    try:
        start = body.index(b"{")
        end = body.rindex(b"}") + 1
        data = json.loads(body[start:end])
    except (ValueError, json.JSONDecodeError) as error:
        raise RequestError("Bandcamp returned malformed download data.") from error
    if not isinstance(data, dict):
        raise RequestError("Bandcamp returned an unexpected download-data format.")
    return data


def _stat_download_url(download_url):
    parts = urlsplit(download_url)
    path = parts.path.replace("/download/", "/statdownload/", 1)
    if path == parts.path:
        raise RequestError("Bandcamp did not provide an official download endpoint.")
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.append((".rand", str(secrets.randbelow(2**31))))
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), parts.fragment))


def _lossless_downloads(track_page_url, tralbum):
    download_page_url = tralbum.get("freeDownloadPage")
    if not isinstance(download_page_url, str) or not download_page_url:
        return []

    download_page_url = upgrade_to_https(urljoin(track_page_url, download_page_url), PAGE_DOMAINS)
    validate_remote_url(download_page_url, PAGE_DOMAINS)
    body, _ = _fetch_bytes(download_page_url, PAGE_DOMAINS, MAX_PAGE_BYTES)
    blob = parse_data_attribute(body.decode("utf-8", errors="replace"), "blob")
    items = blob.get("digital_items") or blob.get("download_items") or []
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return []
    downloads = items[0].get("downloads")
    if not isinstance(downloads, dict):
        return []

    format_extensions = {}
    format_list = blob.get("download_formats")
    if isinstance(format_list, list):
        for item in format_list:
            if isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("file_extension"), str):
                format_extensions[item["name"].strip().lower()] = item["file_extension"].strip().lstrip(".").lower()

    formats = []
    for format_id, download in downloads.items():
        if not isinstance(download, dict) or not isinstance(download.get("url"), str):
            continue
        name = str(download.get("encoding_name") or format_id).strip()
        extension = format_extensions.get(name.lower()) or format_extensions.get(str(format_id).lower())
        extension = extension or name.split("-", 1)[0].lower()
        codec = name.lower().replace(" ", "")
        is_lossless = extension in LOSSLESS_EXTENSIONS or codec in {"alac", "applelossless"}
        if not is_lossless:
            continue

        download_url = upgrade_to_https(urljoin(download_page_url, download["url"]), MEDIA_DOMAINS)
        validate_remote_url(download_url, MEDIA_DOMAINS)
        stat_url = _stat_download_url(download_url)
        stat = _read_json(stat_url, MEDIA_DOMAINS)
        retry_url = stat.get("retry_url")
        if not isinstance(retry_url, str) or not retry_url:
            continue
        audio_url = upgrade_to_https(urljoin(stat_url, retry_url), MEDIA_DOMAINS)
        validate_remote_url(audio_url, MEDIA_DOMAINS)
        token = _register_download(audio_url)
        formats.append({
            "formatId": name.upper(),
            "extension": extension,
            "token": token,
        })

    formats.sort(key=lambda item: (item["extension"] != "flac", item["extension"]))
    return formats


def _register_download(url):
    validate_remote_url(url, MEDIA_DOMAINS)
    token = secrets.token_urlsafe(32)
    expires_at = time.monotonic() + DOWNLOAD_TOKEN_TTL
    with DOWNLOADS_LOCK:
        expired = [key for key, (expiry, _) in DOWNLOADS.items() if expiry <= time.monotonic()]
        for key in expired:
            del DOWNLOADS[key]
        DOWNLOADS[token] = (expires_at, url)
    return token


def _download_url_for_token(token):
    with DOWNLOADS_LOCK:
        entry = DOWNLOADS.pop(token, None)
    if entry is None or entry[0] <= time.monotonic():
        raise RequestError("Der Download-Link ist abgelaufen. Prüfe die Bandcamp-Seite erneut.")
    return entry[1]


def _settings_file():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / APP_DIRECTORY_NAME / "settings.json"


def _default_download_directory():
    return Path.home() / "Downloads"


def get_download_directory():
    settings_path = _settings_file()
    if settings_path.exists():
        try:
            data = json.loads(settings_path.read_text(encoding="utf-8"))
            directory = Path(data["download_directory"]).expanduser()
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise RequestError("Die Download-Einstellungen konnten nicht gelesen werden.") from error
    else:
        directory = _default_download_directory()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise RequestError(f"Download-Ordner kann nicht erstellt werden: {error}") from error
    if not directory.is_dir():
        raise RequestError("Der konfigurierte Download-Speicherort ist kein Ordner.")
    return directory.resolve()


def choose_download_directory():
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as error:
        raise RequestError(f"Ordnerauswahl ist nicht verfügbar: {error}") from error
    try:
        root = tk.Tk()
        try:
            root.withdraw()
            root.attributes("-topmost", True)
            selected = filedialog.askdirectory(
                parent=root,
                title="Download-Ordner wählen",
                initialdir=str(get_download_directory()),
                mustexist=True,
            )
        finally:
            root.destroy()
    except (OSError, RuntimeError, tk.TclError) as error:
        raise RequestError(f"Ordnerauswahl ist nicht verfügbar: {error}") from error
    if not selected:
        return get_download_directory()

    directory = Path(selected).resolve()
    if not directory.is_dir():
        raise RequestError("Der ausgewählte Download-Speicherort ist kein Ordner.")
    settings_path = _settings_file()
    try:
        settings_path.parent.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(
            json.dumps({"download_directory": str(directory)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as error:
        raise RequestError(f"Download-Ordner konnte nicht gespeichert werden: {error}") from error
    return directory


def _unique_destination(directory, filename):
    filename = _safe_filename(filename)
    stem, suffix = Path(filename).stem, Path(filename).suffix
    destination = directory / filename
    counter = 1
    while destination.exists():
        destination = directory / f"{stem} ({counter}){suffix}"
        counter += 1
    return destination


def _has_lossless_signature(path, extension):
    with path.open("rb") as audio_file:
        header = audio_file.read(12)
    extension = extension.lower()
    if extension == "flac":
        return header.startswith(b"fLaC")
    if extension == "wav":
        return len(header) >= 12 and header[:4] in (b"RIFF", b"RF64") and header[8:12] == b"WAVE"
    if extension in {"aiff", "aif"}:
        return len(header) >= 12 and header[:4] == b"FORM" and header[8:12] in (b"AIFF", b"AIFC")
    if extension in {"alac", "m4a"}:
        return len(header) >= 8 and header[4:8] == b"ftyp"
    return False


def save_lossless_download(token, filename):
    media_url = _download_url_for_token(token)
    filename = _safe_filename(filename)
    extension = Path(filename).suffix.lower().lstrip(".")
    if extension not in LOSSLESS_EXTENSIONS:
        raise RequestError("Nur offizielle verlustfreie Audioformate sind zugelassen.")

    directory = get_download_directory()
    temporary_path = None
    try:
        request = Request(media_url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
        with _opener(MEDIA_DOMAINS).open(request, timeout=30) as response:
            validate_remote_url(response.geturl(), MEDIA_DOMAINS)
            content_type = response.headers.get_content_type()
            if not (content_type.startswith("audio/") or content_type == "application/octet-stream"):
                raise RequestError("Bandcamp hat keine Audiodatei zurückgegeben.")
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=".bandcamp-download-",
                suffix=".part",
                dir=directory,
                delete=False,
            ) as output:
                temporary_path = Path(output.name)
                shutil.copyfileobj(response, output, length=1024 * 1024)

        if temporary_path.stat().st_size == 0 or not _has_lossless_signature(temporary_path, extension):
            raise RequestError("Die heruntergeladene Datei passt nicht zum angeforderten verlustfreien Format.")

        while True:
            destination = _unique_destination(directory, filename)
            try:
                descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
                break
            except FileExistsError:
                continue
        try:
            with os.fdopen(descriptor, "wb") as output, temporary_path.open("rb") as source:
                shutil.copyfileobj(source, output, length=1024 * 1024)
        except OSError:
            destination.unlink(missing_ok=True)
            raise
        return {"path": str(destination), "size": destination.stat().st_size}
    except RequestError:
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise RequestError(f"Download fehlgeschlagen: {error}") from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def resolve_bandcamp_page(page_url):
    page_url, tralbum = _read_tralbum(page_url)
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
        track_url = page_url
        track_tralbum = tralbum
        title_link = raw_track.get("title_link")
        if isinstance(title_link, str) and title_link:
            candidate = upgrade_to_https(urljoin(page_url, title_link), PAGE_DOMAINS)
            validate_remote_url(candidate, PAGE_DOMAINS)
            if candidate != page_url:
                track_url, track_tralbum = _read_tralbum(candidate)
        track_current = track_tralbum.get("current") or {}
        if not isinstance(track_current, dict):
            track_current = {}
        track_info = track_tralbum.get("trackinfo") or []
        track_id = raw_track.get("track_id") or raw_track.get("id") or index
        if isinstance(track_info, list) and track_info and isinstance(track_info[0], dict):
            track_id = track_info[0].get("track_id") or track_info[0].get("id") or track_id
        formats = _lossless_downloads(track_url, track_tralbum)
        tracks.append({
            "id": str(track_id),
            "title": str(track_current.get("title") or title),
            "artist": str(track_tralbum.get("artist") or track_current.get("artist") or artist),
            "album": str(track_current.get("album_title") or track_current.get("title") or album),
            "duration": raw_track.get("duration") or (track_info[0].get("duration") if track_info and isinstance(track_info[0], dict) else None),
            "formats": formats,
            "losslessUnavailable": not formats,
        })

    if not tracks:
        raise RequestError("No usable tracks were found on this Bandcamp page.")
    return {"artist": artist, "album": album, "pageUrl": page_url, "tracks": tracks}


def _safe_filename(value):
    value = value.replace("\\", "_").replace("/", "_")
    value = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", value).strip(" .")
    if Path(value).stem.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(
        r"(?:COM|LPT)[1-9]", Path(value).stem, re.IGNORECASE
    ):
        value = f"_{value}"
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
        path = urlsplit(self.path).path
        if path not in {"/api/resolve", "/api/settings/download-directory"}:
            self.send_error(404)
            return
        if not self._origin_is_local():
            self._send_json(403, {"error": "Cross-origin requests are not allowed."})
            return
        if path == "/api/settings/download-directory":
            try:
                directory = choose_download_directory()
                self._send_json(200, {"directory": str(directory)})
            except RequestError as error:
                self._send_json(400, {"error": str(error)})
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
        if parsed.path == "/api/settings":
            if not self._origin_is_local():
                self._send_json(403, {"error": "Cross-origin requests are not allowed."})
                return
            try:
                self._send_json(200, {"directory": str(get_download_directory())})
            except RequestError as error:
                self._send_json(500, {"error": str(error)})
            return
        if parsed.path != "/api/download":
            return super().do_GET()
        if not self._origin_is_local():
            self._send_json(403, {"error": "Cross-origin requests are not allowed."})
            return
        params = parse_qs(parsed.query)
        token = params.get("token", [""])[0]
        filename = _safe_filename(params.get("filename", ["bandcamp-track"])[0])
        try:
            result = save_lossless_download(token, filename)
            self._send_json(200, result)
        except RequestError as error:
            self._send_json(400, {"error": str(error)})


def main():
    parser = argparse.ArgumentParser(description="Run the local Bandcamp Lossless Downloader.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), BackupHandler)
    address = f"http://127.0.0.1:{args.port}/"
    print(f"Bandcamp Lossless Downloader is available at {address}")
    threading.Timer(0.8, webbrowser.open, args=(address,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

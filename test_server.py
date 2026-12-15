import html
import json
import unittest
from unittest.mock import patch

from server import (
    RequestError,
    parse_tralbum,
    resolve_bandcamp_page,
    upgrade_to_https,
    validate_remote_url,
)


class ValidateRemoteUrlTests(unittest.TestCase):
    def test_accepts_bandcamp_and_media_cdn_hosts(self):
        self.assertEqual(
            validate_remote_url("https://artist.bandcamp.com/album/example", ("bandcamp.com",)),
            "https://artist.bandcamp.com/album/example",
        )
        self.assertEqual(
            validate_remote_url("https://t4.bcbits.com/stream/example", ("bcbits.com",)),
            "https://t4.bcbits.com/stream/example",
        )

    def test_rejects_non_https_and_untrusted_hosts(self):
        for url in (
            "http://artist.bandcamp.com/album/example",
            "https://bandcamp.com.example.net/album/example",
            "https://example.net/album/example",
            "https://user@artist.bandcamp.com/album/example",
        ):
            with self.subTest(url=url), self.assertRaises(RequestError):
                validate_remote_url(url, ("bandcamp.com",))

    def test_upgrades_http_bandcamp_links(self):
        self.assertEqual(
            upgrade_to_https("http://artist.bandcamp.com/track/example", ("bandcamp.com",)),
            "https://artist.bandcamp.com/track/example",
        )
        self.assertEqual(
            upgrade_to_https("http://example.net/track/example", ("bandcamp.com",)),
            "http://example.net/track/example",
        )


class ParseTralbumTests(unittest.TestCase):
    def test_reads_track_and_audio_format_data(self):
        payload = {
            "artist": "Test Artist",
            "current": {"title": "Test Album"},
            "trackinfo": [{"title": "Test Track", "file": {"mp3-128": "https://t4.bcbits.com/stream/file"}}],
        }
        page = f'<div data-tralbum="{html.escape(json.dumps(payload), quote=True)}"></div>'
        self.assertEqual(parse_tralbum(page), payload)

    def test_rejects_missing_or_malformed_data(self):
        for page in ("<html></html>", '<div data-tralbum="{bad json}"></div>'):
            with self.subTest(page=page), self.assertRaises(RequestError):
                parse_tralbum(page)

    def test_player_streams_are_never_offered_as_downloads(self):
        payload = {
            "artist": "Test Artist",
            "current": {"title": "Test Album"},
            "trackinfo": [{
                "track_id": 123,
                "title": "Test Track",
                "duration": 120,
                "file": {"mp3-128": "https://t4.bcbits.com/stream/preview"},
            }],
        }
        page = f'<div data-tralbum="{html.escape(json.dumps(payload), quote=True)}"></div>'
        with patch("server._fetch_bytes", return_value=(page.encode(), {})):
            result = resolve_bandcamp_page("https://artist.bandcamp.com/album/test")

        self.assertEqual(result["artist"], "Test Artist")
        self.assertEqual(result["album"], "Test Album")
        self.assertEqual(result["tracks"][0]["id"], "123")
        self.assertEqual(result["tracks"][0]["formats"], [])
        self.assertTrue(result["tracks"][0]["losslessUnavailable"])

    def test_only_official_lossless_downloads_are_returned(self):
        payload = {
            "artist": "Test Artist",
            "current": {"title": "Test Album"},
            "freeDownloadPage": "https://bandcamp.com/download/album",
            "trackinfo": [{"track_id": 123, "title": "Test Track", "duration": 120}],
        }
        page = f'<div data-tralbum="{html.escape(json.dumps(payload), quote=True)}"></div>'
        blob = {
            "digital_items": [{
                "downloads": {
                    "flac": {"encoding_name": "flac", "url": "https://bandcamp.com/download/flac"},
                    "mp3-320": {"encoding_name": "mp3-320", "url": "https://bandcamp.com/download/mp3"},
                },
            }],
            "download_formats": [
                {"name": "FLAC", "file_extension": ".flac"},
                {"name": "MP3", "file_extension": ".mp3"},
            ],
        }
        blob_page = f'<div data-blob="{html.escape(json.dumps(blob), quote=True)}"></div>'
        with (
            patch("server._fetch_bytes", side_effect=[(page.encode(), {}), (blob_page.encode(), {})]),
            patch("server._read_json", return_value={"retry_url": "https://t4.bcbits.com/stream/full"}),
            patch("server._register_download", return_value="local-token"),
        ):
            result = resolve_bandcamp_page("https://artist.bandcamp.com/track/test")

        self.assertEqual(result["tracks"][0]["formats"], [{
            "formatId": "FLAC",
            "extension": "flac",
            "token": "local-token",
        }])
        self.assertFalse(result["tracks"][0]["losslessUnavailable"])


if __name__ == "__main__":
    unittest.main()

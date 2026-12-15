import html
import json
import unittest
from unittest.mock import patch

from server import RequestError, parse_tralbum, resolve_bandcamp_page, upgrade_to_https, validate_remote_url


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

    def test_resolves_track_formats_from_a_bandcamp_page(self):
        payload = {
            "artist": "Test Artist",
            "current": {"title": "Test Album"},
            "trackinfo": [{
                "track_id": 123,
                "title": "Test Track",
                "duration": 120,
                "file": {
                    "mp3-128": "https://t4.bcbits.com/stream/low",
                    "mp3-320": "https://t4.bcbits.com/stream/high",
                    "mp3-320-custom": "https://example.net/not-a-format",
                },
            }],
        }
        page = f'<div data-tralbum="{html.escape(json.dumps(payload), quote=True)}"></div>'
        with patch("server._fetch_bytes", return_value=(page.encode(), {})):
            result = resolve_bandcamp_page("https://artist.bandcamp.com/album/test")

        self.assertEqual(result["artist"], "Test Artist")
        self.assertEqual(result["album"], "Test Album")
        self.assertEqual(result["tracks"][0]["id"], "123")
        self.assertEqual([item["formatId"] for item in result["tracks"][0]["formats"]], ["mp3-320", "mp3-128"])


if __name__ == "__main__":
    unittest.main()

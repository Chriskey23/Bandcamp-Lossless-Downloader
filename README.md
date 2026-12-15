# Bandcamp Owner Backup

A small, self-hosted browser app for keeping a local archive of audio masters and their Bandcamp references.

## Use

1. Serve this directory over `localhost` or HTTPS (for example, `python3 -m http.server 8000`).
2. Open the page, enter artist/release details, and select your original audio files.
3. Use **Backup als ZIP laden** to save an archive containing the audio and a `manifest.json`.

The app stores files in IndexedDB on the current device and does not upload them to a server. Download the ZIP regularly: browser storage can be cleared or limited, and the app cannot recover files from Bandcamp if no authorized download or source file is available. This is a local archive for content you own or are authorized to keep; it does not fetch or extract audio from Bandcamp.

## Development

No build step or external dependencies are required. Open the app through a local HTTP server or deploy these static files to a host that supports HTTPS.

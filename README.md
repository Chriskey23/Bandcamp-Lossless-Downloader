# Bandcamp Owner Backup

A small local app for backing up your own Bandcamp tracks and keeping a browser-based archive of audio masters.

## Use

1. Install Python 3 if it is not already available.
2. Run `python3 server.py` from this directory.
3. Open `http://127.0.0.1:8765/`.
4. Paste a Bandcamp track or album URL and choose a player format to save it, or add your own source audio files to the local archive.
5. Use **Backup als ZIP laden** to save archived files and their metadata in one ZIP.

The app runs only on localhost and does not upload files to a third-party server. The resolver reads Bandcamp's page data and retrieves audio files exposed by the Bandcamp player. These are not necessarily the original files or full-quality downloads. For the original master, use the official artist/download flow or add your own source file. Browser storage can be cleared or limited, so download the ZIP regularly. Use it only for content you own or are authorized to archive.

## Development

No external Python packages or frontend build step are required. The server validates Bandcamp/CDN hosts and rejects cross-origin API requests.

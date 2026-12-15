# Bandcamp Lossless Downloader

A small local Windows app for discovering and downloading official lossless Bandcamp files.

## Use

### Windows

Download and run `BandcampLosslessDownloader.exe` from the latest GitHub Release. It starts a local server and opens the app in your browser.
The executable uses the supplied Bandcamp logo as its Windows icon.

Paste a track or album URL into **Bandcamp URL**. Results appear automatically after the link is entered. Choose an available lossless format for each track; files are saved directly to your Windows **Downloads** folder by default. Use **Ordner ändern** to choose another folder.

### Run from source

1. Install Python 3.
2. Run `python server.py` from this directory.
3. Use the same URL and download flow as the Windows app.

The app runs only on localhost and saves downloads directly to the configured local folder. It only offers formats provided through Bandcamp's official full-download page, such as FLAC, WAV, AIFF, or ALAC. If an official lossless file is unavailable, no MP3 or player-stream fallback is offered. Use it only for content you own or are authorized to download.

## Development

No external Python packages or frontend build step are required to run from source. The server validates Bandcamp/CDN hosts and rejects cross-origin API requests. Rebuild the Windows icon with `python tools/build_icon.py assets/bandcamp-logo.png BandcampLosslessDownloader.ico`. The Windows executable is built by the tagged GitHub Actions release workflow.

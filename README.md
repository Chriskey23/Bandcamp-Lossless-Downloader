# Bandcamp Lossless Downloader

A local downloader for official Bandcamp lossless files such as FLAC, WAV, AIFF, and ALAC. It never falls back to MP3 or player streams, and can archive authorized audio files locally.

## Use

### Windows

Download `BandcampLosslessDownloader.exe` from the latest GitHub Release and run it. It opens the local app in your browser.

### Run from source

1. Install Python 3.
2. Run `python server.py` from this directory.
3. Paste a Bandcamp track or album URL. Only official lossless downloads (such as FLAC, WAV, or AIFF) are offered; MP3 and player streams are never used.
4. Save downloads to the local browser archive, then use **Backup als ZIP laden** to export the archived files and metadata.

The app runs only on localhost and does not upload files to a third-party server. It follows Bandcamp's official full-download page and exposes only lossless formats. If Bandcamp has no official lossless download for a title, the app will not offer a fallback or convert a stream. The local browser archive can be cleared or limited, so download the ZIP regularly. Use it only for content you own or are authorized to archive.

## Development

No external Python packages or frontend build step are required to run from source. The server validates Bandcamp/CDN hosts and rejects cross-origin API requests.

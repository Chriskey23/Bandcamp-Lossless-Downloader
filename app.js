const urlInput = document.querySelector("#bandcamp-url");
const status = document.querySelector("#status");
const releaseSummary = document.querySelector("#release-summary");
const trackList = document.querySelector("#track-list");
const downloadDirectory = document.querySelector("#download-directory");
const chooseDirectoryButton = document.querySelector("#choose-directory");

let lookupTimer;
let lookupSequence = 0;

function isBandcampUrl(value) {
  try {
    const url = new URL(value);
    const host = url.hostname.toLowerCase();
    return ["http:", "https:"].includes(url.protocol)
      && (host === "bandcamp.com" || host.endsWith(".bandcamp.com"))
      && url.pathname.split("/").filter(Boolean).length > 0;
  } catch {
    return false;
  }
}

function formatDuration(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "";
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
}

function trackFilename(track, extension) {
  const base = `${track.artist || "Bandcamp"} - ${track.title || "Track"}`
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_")
    .trim()
    .slice(0, 170) || "bandcamp-track";
  return `${base}.${extension.replace(/[^a-z0-9]/gi, "") || "flac"}`;
}

async function downloadFormat(track, format, button) {
  button.disabled = true;
  status.textContent = `Lade ${track.title} als ${format.formatId} herunter …`;
  try {
    const query = new URLSearchParams({
      token: format.token,
      filename: trackFilename(track, format.extension)
    });
    const response = await fetch(`/api/download?${query}`);
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Download fehlgeschlagen.");
    status.textContent = `Gespeichert: ${result.path}`;
  } catch (error) {
    status.textContent = error.message || "Download fehlgeschlagen.";
  } finally {
    button.disabled = false;
  }
}

function renderResults(result) {
  const heading = [result.artist, result.album].filter(Boolean).join(" — ");
  releaseSummary.replaceChildren();
  if (heading) {
    const title = document.createElement("h2");
    title.textContent = heading;
    const count = document.createElement("p");
    count.textContent = `${result.tracks.length} Track(s)`;
    releaseSummary.append(title, count);
    releaseSummary.hidden = false;
  } else {
    releaseSummary.hidden = true;
  }

  trackList.replaceChildren();
  for (const [index, track] of result.tracks.entries()) {
    const item = document.createElement("li");
    item.className = "track";
    const details = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = `${String(index + 1).padStart(2, "0")} · ${track.title}`;
    const metadata = document.createElement("p");
    metadata.textContent = [track.artist, formatDuration(track.duration)].filter(Boolean).join(" · ");
    details.append(title, metadata);

    const formats = document.createElement("div");
    formats.className = "track-actions";
    if (track.formats.length === 0) {
      const unavailable = document.createElement("p");
      unavailable.className = "unavailable";
      unavailable.textContent = "Kein offizieller verlustfreier Download verfügbar";
      formats.append(unavailable);
    } else {
      for (const format of track.formats) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "download-format";
        button.textContent = `${format.formatId} herunterladen`;
        button.addEventListener("click", () => downloadFormat(track, format, button));
        formats.append(button);
      }
    }
    item.append(details, formats);
    trackList.append(item);
  }
}

async function lookupBandcampUrl(value, sequence) {
  status.textContent = "Bandcamp-Seite wird geladen …";
  trackList.replaceChildren();
  releaseSummary.hidden = true;
  try {
    const response = await fetch("/api/resolve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: value })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Die Bandcamp-Seite konnte nicht gelesen werden.");
    if (sequence !== lookupSequence) return;
    renderResults(result);
    status.textContent = "Verfügbare offizielle verlustfreie Formate werden angezeigt.";
  } catch (error) {
    if (sequence !== lookupSequence) return;
    status.textContent = error.message || "Die Bandcamp-Seite konnte nicht gelesen werden.";
  }
}

function scheduleLookup(delay = 650) {
  clearTimeout(lookupTimer);
  const value = urlInput.value.trim();
  lookupSequence += 1;
  const sequence = lookupSequence;
  if (!value) {
    status.textContent = "";
    trackList.replaceChildren();
    releaseSummary.hidden = true;
    return;
  }
  trackList.replaceChildren();
  releaseSummary.hidden = true;
  if (!isBandcampUrl(value)) {
    status.textContent = "Gib eine vollständige Bandcamp-Track- oder Album-URL ein.";
    trackList.replaceChildren();
    releaseSummary.hidden = true;
    return;
  }
  status.textContent = "Bandcamp-Link erkannt …";
  lookupTimer = setTimeout(() => lookupBandcampUrl(value, sequence), delay);
}

async function loadDownloadDirectory() {
  try {
    const response = await fetch("/api/settings");
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Download-Ordner konnte nicht geladen werden.");
    downloadDirectory.textContent = result.directory;
  } catch (error) {
    downloadDirectory.textContent = error.message || "Download-Ordner nicht verfügbar.";
  }
}

urlInput.addEventListener("input", () => scheduleLookup());
urlInput.addEventListener("change", () => scheduleLookup(0));
urlInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    scheduleLookup(0);
  }
});

chooseDirectoryButton.addEventListener("click", async () => {
  chooseDirectoryButton.disabled = true;
  try {
    const response = await fetch("/api/settings/download-directory", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Download-Ordner konnte nicht geändert werden.");
    downloadDirectory.textContent = result.directory;
  } catch (error) {
    status.textContent = error.message || "Download-Ordner konnte nicht geändert werden.";
  } finally {
    chooseDirectoryButton.disabled = false;
  }
});

loadDownloadDirectory();

const DATABASE_NAME = "bandcamp-flac-downloader";
const STORE_NAME = "tracks";
const form = document.querySelector("#track-form");
const status = document.querySelector("#status");
const trackList = document.querySelector("#track-list");
const emptyState = document.querySelector("#empty-state");
const exportButton = document.querySelector("#export-button");
const bandcampForm = document.querySelector("#bandcamp-form");
const bandcampStatus = document.querySelector("#bandcamp-status");
const bandcampResults = document.querySelector("#bandcamp-results");

function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE_NAME, 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore(STORE_NAME, { keyPath: "id" });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function withStore(mode, operation) {
  const database = await openDatabase();
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, mode);
    const request = operation(transaction.objectStore(STORE_NAME));
    transaction.oncomplete = () => {
      database.close();
      resolve(request?.result);
    };
    transaction.onerror = () => {
      database.close();
      reject(transaction.error);
    };
    transaction.onabort = () => {
      database.close();
      reject(transaction.error || new Error("Die Datenbanktransaktion wurde abgebrochen."));
    };
  });
}

function getAllTracks() {
  return withStore("readonly", (store) => store.getAll());
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function formatDuration(seconds) {
  if (typeof seconds !== "number" || !Number.isFinite(seconds)) return "";
  const minutes = Math.floor(seconds / 60);
  return `${minutes}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
}

function bandcampFilename(track, extension) {
  const base = `${track.artist || "Bandcamp"} - ${track.title || "Track"}`
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_")
    .trim()
    .slice(0, 170) || "bandcamp-track";
  return `${base}.${extension.replace(/[^a-z0-9]/gi, "") || "audio"}`;
}

async function archiveBandcampTrack(track, format, button) {
  button.disabled = true;
  bandcampStatus.textContent = `Lade ${track.title} ins lokale Archiv …`;
  try {
    const query = new URLSearchParams({
      token: format.token,
      filename: bandcampFilename(track, format.extension)
    });
    const response = await fetch(`/api/download?${query}`);
    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.error || "Die Audiodatei konnte nicht geladen werden.");
    }
    const blob = await response.blob();
    const fileName = bandcampFilename(track, format.extension);
    await withStore("readwrite", (store) => store.add({
      id: crypto.randomUUID(),
      artist: track.artist || "Bandcamp",
      release: track.album || "",
      sourceUrl: track.sourceUrl || "",
      fileName,
      mimeType: blob.type || "application/octet-stream",
      size: blob.size,
      addedAt: Date.now(),
      blob
    }));
    bandcampStatus.textContent = `${track.title} wurde im lokalen Archiv gesichert.`;
    await renderTracks();
  } catch (error) {
    bandcampStatus.textContent = error.message || "Die Audiodatei konnte nicht im Archiv gesichert werden.";
  } finally {
    button.disabled = false;
  }
}

function renderBandcampResults(result) {
  bandcampResults.replaceChildren();
  for (const track of result.tracks) {
    const item = document.createElement("li");
    item.className = "track";
    const details = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = track.title;
    const metadata = document.createElement("p");
    metadata.textContent = [track.artist, track.album, formatDuration(track.duration)].filter(Boolean).join(" · ");
    details.append(title, metadata);
    const actions = document.createElement("div");
    actions.className = "track-actions";

    if (track.formats.length === 0) {
      const unavailable = document.createElement("p");
      unavailable.textContent = "Kein verlustfreier offizieller Download verfügbar";
      actions.append(unavailable);
    } else {
      for (const format of track.formats) {
        const downloadButton = document.createElement("button");
        downloadButton.type = "button";
        downloadButton.className = "download-format";
        downloadButton.textContent = `${format.formatId} direkt laden`;
        downloadButton.addEventListener("click", () => {
          const filename = bandcampFilename(track, format.extension);
          const query = new URLSearchParams({ token: format.token, filename });
          window.location.assign(`/api/download?${query}`);
        });
        const archiveButton = document.createElement("button");
        archiveButton.type = "button";
        archiveButton.textContent = "Im Archiv sichern";
        archiveButton.addEventListener("click", () => {
          archiveBandcampTrack({ ...track, sourceUrl: result.pageUrl }, format, archiveButton);
        });
        actions.append(downloadButton, archiveButton);
      }
    }

    item.append(details, actions);
    bandcampResults.append(item);
  }
}

bandcampForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = bandcampForm.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  bandcampResults.replaceChildren();
  bandcampStatus.textContent = "Bandcamp-Seite wird geprüft …";
  try {
    const response = await fetch("/api/resolve", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: bandcampForm.elements.url.value.trim() })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Die Bandcamp-Seite konnte nicht gelesen werden.");
    renderBandcampResults(result);
    bandcampStatus.textContent = `${result.tracks.length} Track(s) gefunden.`;
  } catch (error) {
    bandcampStatus.textContent = error.message || "Die Bandcamp-Seite konnte nicht gelesen werden.";
  } finally {
    submitButton.disabled = false;
  }
});

function safePathSegment(value) {
  return value
    .normalize("NFKC")
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, "_")
    .replace(/^\.+$/, "_")
    .trim()
    .slice(0, 100) || "Unbenannt";
}

function crc32(bytes) {
  let crc = -1;
  for (const byte of bytes) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit += 1) {
      crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
    }
  }
  return (crc ^ -1) >>> 0;
}

function dosDateTime(date) {
  const year = Math.max(1980, date.getFullYear());
  const dosDate = ((year - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
  const dosTime = (date.getHours() << 11) | (date.getMinutes() << 5) | Math.floor(date.getSeconds() / 2);
  return { dosDate, dosTime };
}

function zipArchive(entries) {
  const encoder = new TextEncoder();
  const localParts = [];
  const centralParts = [];
  let offset = 0;

  for (const entry of entries) {
    const name = encoder.encode(entry.name);
    const contents = entry.contents;
    const checksum = crc32(contents);
    const { dosDate, dosTime } = dosDateTime(entry.date);
    const localHeader = new Uint8Array(30 + name.length);
    const localView = new DataView(localHeader.buffer);
    localView.setUint32(0, 0x04034b50, true);
    localView.setUint16(4, 20, true);
    localView.setUint16(6, 0x0800, true);
    localView.setUint16(8, 0, true);
    localView.setUint16(10, dosTime, true);
    localView.setUint16(12, dosDate, true);
    localView.setUint32(14, checksum, true);
    localView.setUint32(18, contents.length, true);
    localView.setUint32(22, contents.length, true);
    localView.setUint16(26, name.length, true);
    localView.setUint16(28, 0, true);
    localHeader.set(name, 30);
    localParts.push(localHeader, contents);

    const centralHeader = new Uint8Array(46 + name.length);
    const centralView = new DataView(centralHeader.buffer);
    centralView.setUint32(0, 0x02014b50, true);
    centralView.setUint16(4, 20, true);
    centralView.setUint16(6, 20, true);
    centralView.setUint16(8, 0x0800, true);
    centralView.setUint16(10, 0, true);
    centralView.setUint16(12, dosTime, true);
    centralView.setUint16(14, dosDate, true);
    centralView.setUint32(16, checksum, true);
    centralView.setUint32(20, contents.length, true);
    centralView.setUint32(24, contents.length, true);
    centralView.setUint16(28, name.length, true);
    centralView.setUint16(30, 0, true);
    centralView.setUint16(32, 0, true);
    centralView.setUint16(34, 0, true);
    centralView.setUint16(36, 0, true);
    centralView.setUint32(38, 0, true);
    centralView.setUint32(42, offset, true);
    centralHeader.set(name, 46);
    centralParts.push(centralHeader);
    offset += localHeader.length + contents.length;
  }

  const centralDirectory = new Blob(centralParts);
  const centralSize = centralParts.reduce((total, part) => total + part.length, 0);
  const endRecord = new Uint8Array(22);
  const endView = new DataView(endRecord.buffer);
  endView.setUint32(0, 0x06054b50, true);
  endView.setUint16(4, 0, true);
  endView.setUint16(6, 0, true);
  endView.setUint16(8, entries.length, true);
  endView.setUint16(10, entries.length, true);
  endView.setUint32(12, centralSize, true);
  endView.setUint32(16, offset, true);
  endView.setUint16(20, 0, true);

  return new Blob([...localParts, centralDirectory, endRecord], { type: "application/zip" });
}

async function renderTracks() {
  const tracks = (await getAllTracks()).sort((a, b) => b.addedAt - a.addedAt);
  trackList.replaceChildren();
  emptyState.hidden = tracks.length > 0;
  exportButton.disabled = tracks.length === 0;

  for (const track of tracks) {
    const item = document.createElement("li");
    item.className = "track";
    const details = document.createElement("div");
    const title = document.createElement("h3");
    title.textContent = track.fileName;
    const metadata = document.createElement("p");
    metadata.textContent = [track.artist, track.release, formatBytes(track.size)].filter(Boolean).join(" · ");
    details.append(title, metadata);

    const actions = document.createElement("div");
    actions.className = "track-actions";
    const downloadButton = document.createElement("button");
    downloadButton.type = "button";
    downloadButton.textContent = "Datei laden";
    downloadButton.addEventListener("click", () => saveBlob(track.blob, track.fileName));
    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.textContent = "Entfernen";
    deleteButton.addEventListener("click", async () => {
      await withStore("readwrite", (store) => store.delete(track.id));
      status.textContent = `${track.fileName} wurde aus dem Browserarchiv entfernt.`;
      await renderTracks();
    });
    actions.append(downloadButton, deleteButton);
    item.append(details, actions);
    trackList.append(item);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitButton = form.querySelector('button[type="submit"]');
  const data = new FormData(form);
  const files = Array.from(data.getAll("files")).filter((entry) => entry instanceof File && entry.size > 0);
  if (files.length === 0) {
    status.textContent = "Bitte wähle mindestens eine Audiodatei aus.";
    return;
  }

  submitButton.disabled = true;
  status.textContent = "Dateien werden lokal gespeichert …";
  try {
    const artist = String(data.get("artist")).trim();
    const release = String(data.get("release")).trim();
    const sourceUrl = String(data.get("sourceUrl")).trim();
    await withStore("readwrite", (store) => {
      for (const file of files) {
        store.add({
          id: crypto.randomUUID(),
          artist,
          release,
          sourceUrl,
          fileName: file.name,
          mimeType: file.type || "application/octet-stream",
          size: file.size,
          addedAt: Date.now(),
          blob: file
        });
      }
    });
    form.elements.files.value = "";
    status.textContent = `${files.length} Datei(en) wurden in diesem Browser gesichert.`;
    await renderTracks();
  } catch (error) {
    console.error("Speichern der Audiodateien fehlgeschlagen:", error);
    status.textContent = "Speichern fehlgeschlagen. Prüfe den verfügbaren Browserspeicher und versuche es erneut.";
  } finally {
    submitButton.disabled = false;
  }
});

exportButton.addEventListener("click", async () => {
  exportButton.disabled = true;
  status.textContent = "ZIP-Backup wird erstellt …";
  try {
    const tracks = await getAllTracks();
    const entries = [];
    const manifest = [];
    for (const track of tracks) {
      const path = [
        safePathSegment(track.artist),
        safePathSegment(track.release || "Singles"),
        safePathSegment(track.fileName)
      ].join("/");
      entries.push({
        name: path,
        contents: new Uint8Array(await track.blob.arrayBuffer()),
        date: new Date(track.addedAt)
      });
      manifest.push({
        path,
        artist: track.artist,
        release: track.release,
        sourceUrl: track.sourceUrl,
        fileName: track.fileName,
        mimeType: track.mimeType,
        size: track.size,
        addedAt: new Date(track.addedAt).toISOString()
      });
    }
    entries.push({
      name: "manifest.json",
      contents: new TextEncoder().encode(JSON.stringify({ exportedAt: new Date().toISOString(), tracks: manifest }, null, 2)),
      date: new Date()
    });
    saveBlob(zipArchive(entries), "musik-backup.zip");
    status.textContent = `${tracks.length} Track(s) als ZIP exportiert.`;
  } catch (error) {
    console.error("ZIP-Export fehlgeschlagen:", error);
    status.textContent = "ZIP-Export fehlgeschlagen. Prüfe den verfügbaren Arbeitsspeicher und versuche es erneut.";
  } finally {
    exportButton.disabled = false;
  }
});

if (navigator.storage?.persist) {
  navigator.storage.persist().then((granted) => {
    if (!granted) status.textContent = "Browser-Speicher ist nicht dauerhaft garantiert. Lade regelmäßig ein ZIP-Backup herunter.";
  }).catch((error) => console.error("Anfrage für dauerhaften Browserspeicher fehlgeschlagen:", error));
}

renderTracks().catch((error) => {
  console.error("Bibliothek konnte nicht geladen werden:", error);
  status.textContent = "Bibliothek konnte nicht geöffnet werden. Öffne die Anwendung über localhost oder HTTPS.";
});

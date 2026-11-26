/** Hands an in-memory file to the browser's download mechanism through a blob URL. The URL is created here from bytes already held in memory; no server text ever becomes a link. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob), a = document.createElement("a");
  a.setAttribute("download", filename.replace(/[^A-Za-z0-9_.-]/g, "_")); a.rel = "noopener"; a.style.display = "none"; a.setAttribute("href", url);
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

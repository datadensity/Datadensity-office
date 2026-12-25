/**
 * Shrinks a large photo in the browser before upload, so a phone picture of
 * an Aadhaar card doesn't take minutes on a slow connection. Re-encoding also
 * drops the photo's metadata (location, camera). PDFs and small images are
 * returned unchanged.
 */
export async function shrinkImage(
  file: File,
  { maxSide = 2000, maxBytes = 1_500_000 } = {},
): Promise<File> {
  if (!/^image\/(jpeg|png)$/.test(file.type) || file.size <= maxBytes) return file;
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file); // applies the EXIF rotation
  } catch {
    return file; // the server decides whether it is readable
  }
  const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bitmap.width * scale);
  canvas.height = Math.round(bitmap.height * scale);
  const context = canvas.getContext("2d");
  if (!context) return file;
  context.fillStyle = "#fff"; // transparent PNG areas become white, not black
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, "image/jpeg", 0.85),
  );
  if (!blob || blob.size >= file.size) return file;
  return new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" });
}

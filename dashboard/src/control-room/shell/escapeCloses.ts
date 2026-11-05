/** Escape closes a sheet or the side column. On a desktop page there is nothing to
 *  close, and leaving would throw away unsaved edits. */
export function escapeCloses({ phone, closeVisible }: { phone: boolean; closeVisible: boolean }): boolean {
  return phone || closeVisible;
}

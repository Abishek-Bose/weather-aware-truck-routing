export const POPUP_GAP = 12

interface Size {
  width: number
  height: number
}

/** Popup corner for a pointer at (x, y): flips left or up when it would leave the container. */
export function popupPosition(
  x: number,
  y: number,
  popup: Size,
  container: Size,
): { left: number; top: number } {
  const flipX = x + POPUP_GAP + popup.width > container.width
  const flipY = y + POPUP_GAP + popup.height > container.height
  const left = flipX ? x - POPUP_GAP - popup.width : x + POPUP_GAP
  const top = flipY ? y - POPUP_GAP - popup.height : y + POPUP_GAP
  return { left: Math.max(0, left), top: Math.max(0, top) }
}

import { describe, expect, it } from 'vitest'
import { popupPosition } from './popup'

const popup = { width: 240, height: 120 }
const container = { width: 986, height: 600 }

describe('popupPosition', () => {
  it('opens below and right of the pointer when there is room', () => {
    expect(popupPosition(100, 100, popup, container)).toEqual({ left: 112, top: 112 })
  })
  it('flips left when it would pass the right edge', () => {
    expect(popupPosition(926, 100, popup, container)).toEqual({ left: 926 - 12 - 240, top: 112 })
  })
  it('flips up when it would pass the bottom edge', () => {
    expect(popupPosition(100, 560, popup, container)).toEqual({ left: 112, top: 560 - 12 - 120 })
  })
  it('flips both ways in the bottom-right corner and never goes negative', () => {
    expect(popupPosition(980, 590, popup, container)).toEqual({ left: 728, top: 458 })
    expect(popupPosition(5, 5, { width: 2000, height: 2000 }, container)).toEqual({
      left: 0,
      top: 0,
    })
  })
  it('stays put at the exact edge', () => {
    expect(popupPosition(986 - 12 - 240, 100, popup, container).left).toBe(986 - 240)
  })
})

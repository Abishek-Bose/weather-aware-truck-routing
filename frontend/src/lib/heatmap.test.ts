import { describe, expect, it } from 'vitest'
import { sampleHeatmap } from '../api/fixtures'
import {
  HEATMAP_OPACITY,
  buildColorBuffers,
  cellPositions,
  layerOpacity,
  shadingLevels,
} from './heatmap'

describe('buildColorBuffers', () => {
  const cells = sampleHeatmap.cells.lat.length

  it('makes one RGBA buffer per hour sized cells x 4', () => {
    const buffers = buildColorBuffers(sampleHeatmap, 'risk')
    expect(buffers).toHaveLength(sampleHeatmap.hours)
    expect(buffers.every((b) => b.length === cells * 4)).toBe(true)
  })

  it('maps server levels to level colours and makes -1 fully transparent', () => {
    const hm = {
      ...sampleHeatmap,
      hours: 2,
      cells: { lat: [40, 41], lon: [-90, -91] },
      levels: {
        overall: [-1, 4, 0, -1],
        wind: [3, 3, 1, 2],
        rain: [0, 0, 0, 0],
        snow: [-1, -1, -1, -1],
      },
    }
    const [h0, h1] = buildColorBuffers(hm, 'risk')
    expect(Array.from(h0.slice(0, 4))).toEqual([0, 0, 0, 0]) // cell 0, hour 0: no forecast
    expect(Array.from(h0.slice(4, 8))).toEqual([0x16, 0xa3, 0x4a, 102]) // cell 1, hour 0: Low, a pale tint
    expect(Array.from(h1.slice(0, 4))).toEqual([0x7e, 0x22, 0xce, 255]) // cell 0, hour 1: No Travel
    expect(Array.from(h1.slice(4, 8))).toEqual([0, 0, 0, 0])
  })

  it('reads each metric from its own array', () => {
    const hm = {
      ...sampleHeatmap,
      hours: 1,
      cells: { lat: [40], lon: [-90] },
      levels: { overall: [0], wind: [3], rain: [1], snow: [-1] },
    }
    const color = (m: 'risk' | 'wind' | 'rain' | 'snow') => Array.from(buildColorBuffers(hm, m)[0])
    expect(color('risk')).toEqual([0x16, 0xa3, 0x4a, 102])
    expect(color('wind')).toEqual([0xdc, 0x26, 0x26, 255]) // Severe
    expect(color('rain')).toEqual([0xca, 0x8a, 0x04, 255]) // Moderate
    expect(color('snow')).toEqual([0, 0, 0, 0])
  })

  it('lays out cell positions as lon, lat pairs', () => {
    const p = cellPositions(sampleHeatmap)
    expect(p).toHaveLength(cells * 2)
    expect([p[0], p[1]]).toEqual([sampleHeatmap.cells.lon[0], sampleHeatmap.cells.lat[0]])
  })

  it('draws Low much lighter than Moderate and higher, and the legend matches', () => {
    const swatches = shadingLevels()
    expect(swatches[0].alpha).toBeCloseTo(0.18)
    expect(swatches.slice(1).every((s) => s.alpha === HEATMAP_OPACITY)).toBe(true)
  })

  it('converts a visible opacity to the value deck.gl needs (it applies a 1/2.2 gamma)', () => {
    expect(layerOpacity(HEATMAP_OPACITY)).toBeCloseTo(0.45 ** 2.2)
    expect(layerOpacity(HEATMAP_OPACITY) ** (1 / 2.2)).toBeCloseTo(HEATMAP_OPACITY)
    expect(layerOpacity(0)).toBe(0)
  })

  it('has five level swatches', () => {
    expect(shadingLevels().map((l) => l.label)).toEqual([
      'Low',
      'Moderate',
      'High',
      'Severe',
      'No Travel',
    ])
  })
})

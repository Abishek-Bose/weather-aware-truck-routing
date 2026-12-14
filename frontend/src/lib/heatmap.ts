import type { HeatmapResponse, Metric } from '../api/types'
import { LEVELS } from './levels'
import { hexToRgb } from './mapData'

export const METRICS: { metric: Metric; label: string }[] = [
  { metric: 'risk', label: 'Risk' },
  { metric: 'wind', label: 'Wind' },
  { metric: 'rain', label: 'Rain' },
  { metric: 'snow', label: 'Snow' },
]

export const HEATMAP_OPACITY = 0.45 // the opacity the user sees, and the legend shows

// deck.gl applies a gamma to a layer's `opacity` prop: layer-uniforms.js in @deck.gl/core sends
// Math.pow(opacity, 1 / 2.2) to the shader. Passing `visible ** 2.2` makes the drawn opacity
// equal the visible one, so the map and the legend swatches match.
export const layerOpacity = (visible: number): number => visible ** 2.2
export const MILE_M = 1609.344

// Low cells are a pale tint so the Moderate and higher cells and the route dots stand out.
export const LOW_ALPHA = 0.4

// The server decides every level. The client only maps level 0..4 to the level colours.
const SOURCE: Record<Metric, keyof HeatmapResponse['levels']> = {
  risk: 'overall',
  wind: 'wind',
  rain: 'rain',
  snow: 'snow',
}

export const METRIC_TITLE: Record<Metric, string> = {
  risk: 'Overall risk',
  wind: 'Wind risk at this load',
  rain: 'Rain risk',
  snow: 'Snow risk',
}

const LEVEL_RGB = LEVELS.slice(0, 5).map((l) => hexToRgb(l.color))

const alphaOf = (level: number) => Math.round(255 * (level === 0 ? LOW_ALPHA : 1))

/** The five level swatches for the legend, with the opacity the map really shows. */
export const shadingLevels = () =>
  LEVELS.slice(0, 5).map((l, i) => ({
    label: l.label,
    rgb: LEVEL_RGB[i],
    alpha: (alphaOf(i) / 255) * HEATMAP_OPACITY,
  }))

/**
 * One RGBA buffer per hour, built once per response and metric. Unknown (-1) is fully
 * transparent. Opacity is applied by the layer, not baked in.
 */
export function buildColorBuffers(hm: HeatmapResponse, metric: Metric): Uint8Array[] {
  const cells = hm.cells.lat.length
  const levels = hm.levels[SOURCE[metric]]
  return Array.from({ length: hm.hours }, (_, hour) => {
    const buffer = new Uint8Array(cells * 4)
    for (let cell = 0; cell < cells; cell++) {
      const level = levels[cell * hm.hours + hour]
      if (level < 0 || level > 4) continue // stays [0, 0, 0, 0]
      buffer.set(LEVEL_RGB[level], cell * 4)
      buffer[cell * 4 + 3] = alphaOf(level)
    }
    return buffer
  })
}

/** Cell centres as [lon, lat] pairs, built once per response. */
export function cellPositions(hm: HeatmapResponse): Float64Array {
  const out = new Float64Array(hm.cells.lat.length * 2)
  hm.cells.lat.forEach((lat, i) => {
    out[i * 2] = hm.cells.lon[i]
    out[i * 2 + 1] = lat
  })
  return out
}

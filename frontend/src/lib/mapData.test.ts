import { describe, expect, it } from 'vitest'
import { samplePlan } from '../api/fixtures'
import {
  BASE_WIDTH,
  DIM_ALPHA,
  OUTLINE_EXTRA,
  RECOMMENDED_EXTRA,
  boundsOf,
  checkpointData,
  checkpointSize,
  drawOrder,
  iconFor,
  labelData,
  outlineData,
  pointAlong,
  stretchData,
} from './mapData'
import { LEVELS } from './levels'

const routes = samplePlan.routes
const none = { recommendedId: null, hoveredId: null, selectedId: null }

describe('stretchData', () => {
  it('draws the recommended route last and thicker', () => {
    const data = stretchData(routes, { ...none, recommendedId: 'A' })
    expect(data[data.length - 1].routeId).toBe('A')
    expect(drawOrder(routes, 'A').map((r) => r.id)).toEqual(['B', 'C', 'A'])
    const widths = (id: string) => new Set(data.filter((d) => d.routeId === id).map((d) => d.width))
    expect(widths('A')).toEqual(new Set([BASE_WIDTH + RECOMMENDED_EXTRA]))
    expect(widths('B')).toEqual(new Set([BASE_WIDTH]))
  })

  it('dims other routes to 60% unless hovered or selected, keeping risk colours', () => {
    const state = { recommendedId: 'B' as const, hoveredId: 'A' as const, selectedId: null }
    const data = stretchData(routes, state)
    const alpha = (id: string) => data.find((d) => d.routeId === id)!.color[3]
    expect(alpha('B')).toBe(255)
    expect(alpha('A')).toBe(255)
    expect(alpha('C')).toBe(DIM_ALPHA)
    expect(DIM_ALPHA).toBe(153)
    const selected = stretchData(routes, { ...none, selectedId: 'C' })
    expect(selected.find((d) => d.routeId === 'C')!.color[3]).toBe(255)
    // A dimmed route keeps its level colour (Low is green #16A34A).
    const low = stretchData(routes, none).find((d) => d.level === 'Low')!
    expect(low.color.slice(0, 3)).toEqual([0x16, 0xa3, 0x4a])
  })

  it('dashes only Unknown stretches', () => {
    const data = stretchData(routes, none)
    expect(data.some((d) => d.level === 'Unknown' && d.dashed)).toBe(true)
    expect(data.filter((d) => d.level !== 'Unknown').every((d) => !d.dashed)).toBe(true)
  })
})

describe('outlineData', () => {
  it('is 3 px wider than the stretches', () => {
    const state = { ...none, recommendedId: 'B' as const }
    const outlines = outlineData(routes, state)
    expect(outlines.find((o) => o.routeId === 'B')!.width).toBe(
      BASE_WIDTH + RECOMMENDED_EXTRA + OUTLINE_EXTRA,
    )
    expect(outlines.find((o) => o.routeId === 'A')!.width).toBe(BASE_WIDTH + OUTLINE_EXTRA)
  })
})

describe('labels, checkpoints and bounds', () => {
  it('places one label per route about 40% along the geometry', () => {
    const labels = labelData(routes)
    expect(labels.map((l) => l.routeId)).toEqual(['A', 'B', 'C'])
    const [a, b] = [
      [0, 0],
      [10, 0],
    ] as [number, number][]
    expect(pointAlong([a, b], 0.4)[0]).toBeCloseTo(4)
  })

  it('draws every checkpoint of every route', () => {
    const total = routes.reduce((n, r) => n + r.checkpoints.length, 0)
    expect(checkpointData(routes, 'B')).toHaveLength(total)
  })

  it('computes bounds and handles no paths', () => {
    expect(
      boundsOf([
        [
          [1, 2],
          [3, 4],
        ],
        [[0, 5]],
      ]),
    ).toEqual([
      [0, 2],
      [3, 5],
    ])
    expect(boundsOf([])).toBeNull()
  })

  it('shrinks only Low checkpoints at low zoom', () => {
    expect(checkpointSize('Low', true)).toBeLessThan(checkpointSize('Low', false))
    expect(checkpointSize('High', true)).toBe(checkpointSize('High', false))
  })
})

describe('iconFor', () => {
  it('gives a distinct, cached SVG icon per level', () => {
    const urls = LEVELS.map((l) => iconFor(l.level).url)
    expect(new Set(urls).size).toBe(LEVELS.length)
    expect(iconFor('No Travel')).toBe(iconFor('No Travel'))
    expect(iconFor('Severe').id).toBe('Severe')
    expect(decodeURIComponent(iconFor('Unknown').url)).toContain('stroke-dasharray')
  })
})

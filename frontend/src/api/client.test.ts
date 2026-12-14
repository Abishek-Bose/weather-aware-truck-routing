import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiRequestError, geocode, getHeatmap, postPlan } from './client'
import { sampleHeatmap, samplePlan } from './fixtures'
import type { PlanRequest } from './types'

const req = {} as PlanRequest

const reply = (status: number, body: unknown, raw = false) =>
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValue(new Response(raw ? (body as string) : JSON.stringify(body), { status })),
  )

const messageOf = async (p: Promise<unknown>) =>
  p.then(
    () => 'resolved',
    (e: ApiRequestError) => e.message,
  )

afterEach(() => vi.unstubAllGlobals())

describe('postPlan', () => {
  it('returns a valid plan', async () => {
    reply(200, samplePlan)
    expect((await postPlan(req)).plan_id).toBe(samplePlan.plan_id)
  })

  it.each([
    ['empty body', ''],
    ['non-JSON body', '<html>oops</html>'],
  ])('rejects a 2xx with an %s', async (_, body) => {
    reply(200, body, true)
    expect(await messageOf(postPlan(req))).toBe('Unexpected response from the server')
  })

  it('rejects a plan missing required keys', async () => {
    reply(200, { plan_id: 'x', routes: [] })
    expect(await messageOf(postPlan(req))).toBe('Unexpected response from the server')
    reply(200, { ...samplePlan, routes: [{ id: 'A' }] })
    expect(await messageOf(postPlan(req))).toBe('Unexpected response from the server')
  })

  it('maps 429 to a wait message, even when detail is present', async () => {
    reply(429, { detail: 'Request was throttled. Expected available in 30 seconds.' })
    expect(await messageOf(postPlan(req))).toBe('Too many requests, wait a minute and retry')
  })

  it('uses detail, then error, and a generic message for a non-string error', async () => {
    reply(403, { detail: 'Not allowed' })
    expect(await messageOf(postPlan(req))).toBe('Not allowed')
    reply(400, { error: 'Bad input', fields: { load_lb: ['Too high'] } })
    const err = await postPlan(req).catch((e: ApiRequestError) => e)
    expect((err as ApiRequestError).body.fields).toEqual({ load_lb: ['Too high'] })
    reply(500, { error: { nested: true } })
    expect(await messageOf(postPlan(req))).toBe('Something went wrong. Retry')
  })

  it('explains a network failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    expect(await messageOf(postPlan(req))).toBe(
      "Can't reach the server. Check your connection and retry",
    )
  })

  it('times out after 45 s', async () => {
    const expired = new AbortController()
    expired.abort()
    const spy = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(expired.signal)
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('x', 'AbortError')))
    expect(await messageOf(postPlan(req))).toBe('The request timed out. Retry')
    expect(spy).toHaveBeenCalledWith(45_000)
    spy.mockRestore()
  })

  it('rethrows a cancel from the caller', async () => {
    const controller = new AbortController()
    controller.abort()
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new DOMException('x', 'AbortError')))
    await expect(postPlan(req, controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('geocode', () => {
  it('accepts a plain array and rejects other shapes', async () => {
    reply(200, [{ label: 'Chicago', lat: 41.9, lon: -87.6 }])
    expect(await geocode('Chi')).toHaveLength(1)
    reply(200, { results: [] })
    expect(await messageOf(geocode('Chi'))).toBe('Unexpected response from the server')
    reply(200, [{ label: 'x' }])
    expect(await messageOf(geocode('Chi'))).toBe('Unexpected response from the server')
  })
})

describe('getHeatmap', () => {
  it('returns a consistent heatmap and rejects mismatched array lengths', async () => {
    reply(200, sampleHeatmap)
    expect((await getHeatmap('sample')).hours).toBe(49)
    reply(200, { ...sampleHeatmap, levels: { ...sampleHeatmap.levels, overall: [1, 2] } })
    expect(await messageOf(getHeatmap('sample'))).toBe('Unexpected response from the server')
  })

  it('rejects a plan without truck tracks', async () => {
    reply(200, {
      ...samplePlan,
      routes: samplePlan.routes.map((r) => ({ ...r, truck_track: undefined })),
    })
    expect(await messageOf(postPlan(req))).toBe('Unexpected response from the server')
  })
})

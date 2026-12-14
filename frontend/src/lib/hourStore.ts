import { useSyncExternalStore } from 'react'

export const MAX_HOUR = 48

/** Tiny external store for the slider hour. Only components that read it re-render. */
export interface HourStore {
  get: () => number
  set: (hour: number) => void
  subscribe: (listener: () => void) => () => void
}

export function createHourStore(): HourStore {
  let hour = 0
  const listeners = new Set<() => void>()
  return {
    get: () => hour,
    set: (next) => {
      const clamped = Math.min(MAX_HOUR, Math.max(0, Math.round(next)))
      if (clamped === hour) return
      hour = clamped
      listeners.forEach((l) => l())
    },
    subscribe: (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  }
}

export const useHour = (store: HourStore): number =>
  useSyncExternalStore(store.subscribe, store.get)

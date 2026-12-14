import { useMutation, useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { getHeatmap, postPlan } from './api/client'
import type { PlanRequest } from './api/types'

/** Plan mutation. A new search aborts the previous request. */
export function usePlan() {
  const controller = useRef<AbortController | null>(null)
  const mutation = useMutation({
    mutationFn: (req: PlanRequest) => {
      controller.current?.abort()
      controller.current = new AbortController()
      return postPlan(req, controller.current.signal)
    },
  })
  return mutation
}

/** Heatmap for a finished plan. Fetched once per plan id; scrubbing the hour never refetches. */
export function useHeatmap(planId: string | null) {
  return useQuery({
    queryKey: ['heatmap', planId],
    queryFn: ({ signal }) => getHeatmap(planId as string, signal),
    enabled: planId !== null,
    staleTime: Infinity,
    retry: false,
  })
}

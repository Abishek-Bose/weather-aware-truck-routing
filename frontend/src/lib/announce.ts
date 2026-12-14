import type { PlanResponse } from '../api/types'

export function announcement(plan: PlanResponse): string {
  const n = plan.routes.length
  const found = `${n} ${n === 1 ? 'route' : 'routes'} found`
  const { recommended_id, no_safe_route } = plan.recommendation
  if (no_safe_route) return `${found}, do not depart at this time`
  if (recommended_id) return `${found}, Route ${recommended_id} recommended`
  return `${found}, not enough forecast to recommend a route`
}

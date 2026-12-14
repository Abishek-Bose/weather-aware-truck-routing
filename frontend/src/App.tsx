import Box from '@mui/material/Box'
import Button from '@mui/material/Button'
import Chip from '@mui/material/Chip'
import Skeleton from '@mui/material/Skeleton'
import Typography from '@mui/material/Typography'
import { Suspense, lazy, useRef, useState } from 'react'
import type { Metric } from './api/types'
import { ApiRequestError } from './api/client'
import type { PlanRequest, Route, RouteId } from './api/types'
import CheckpointList from './components/CheckpointList'
import RecommendationBanner from './components/RecommendationBanner'
import RouteCards from './components/RouteCards'
import TripPanel, { type TripPanelHandle } from './components/TripPanel'
import { useHeatmap, usePlan } from './hooks'
import { createHourStore } from './lib/hourStore'
import { announcement } from './lib/announce'
import { LEVEL_COLORS, visuallyHidden } from './theme'

// The map and forecast bar (maplibre, deck.gl, MUI slider) load after the form and cards have painted.
const MapView = lazy(() => import('./components/MapView'))
const ForecastBar = lazy(() => import('./components/ForecastBar'))

const NO_ROUTES: Route[] = []

export default function App() {
  const plan = usePlan()
  const [lastRequest, setLastRequest] = useState<PlanRequest | null>(null)
  const [selectedId, setSelectedId] = useState<RouteId | null>(null)
  const [panelKey, setPanelKey] = useState(0)
  const [fitTick, setFitTick] = useState(0)
  const select = (id: RouteId) => {
    setSelectedId(id)
    setFitTick((t) => t + 1)
  }
  const [hourStore] = useState(createHourStore)
  const [metric, setMetric] = useState<Metric>('risk')
  const [demo, setDemo] = useState(false)
  const panel = useRef<TripPanelHandle>(null)
  const [hoveredId, setHoveredId] = useState<RouteId | null>(null)

  const search = (req: PlanRequest) => {
    setLastRequest(req)
    setSelectedId(null)
    hourStore.set(0)
    plan.mutate(req)
  }
  // Leaving the demo clears the storm plan and heatmap, so recorded data never looks live.
  const leaveDemo = () => {
    plan.reset()
    setDemo(false)
    setLastRequest(null)
    setSelectedId(null)
    hourStore.set(0)
    setPanelKey((k) => k + 1) // a fresh, empty form
  }

  // Retry sends the current form values when they are valid, else the last request.
  const retry = () => {
    const req = panel.current?.currentRequest() ?? lastRequest
    if (req) search(req)
  }

  const data = plan.data
  const heatmap = useHeatmap(data && !plan.isPending ? data.plan_id : null)
  const heatmapStatus = !data
    ? 'idle'
    : heatmap.isError
      ? 'error'
      : heatmap.data
        ? 'ready'
        : 'loading'
  const routes = data?.routes ?? NO_ROUTES
  // Checkpoint details for the selected route, else the recommended one, else the first ranked.
  const checkpointRoute =
    routes.find((r) => r.id === selectedId) ??
    routes.find((r) => r.id === data?.recommendation.recommended_id) ??
    routes.find((r) => r.id === data?.recommendation.ranked_ids[0])
  const fieldErrors = plan.error instanceof ApiRequestError ? plan.error.body.fields : undefined

  return (
    <Box
      sx={{
        height: '100vh',
        display: 'grid',
        gridTemplateColumns: '380px 1fr',
        gridTemplateRows: '1fr 96px',
        overflow: 'hidden',
      }}
    >
      <Box
        component="aside"
        sx={{
          gridRow: '1 / 3',
          display: 'flex',
          flexDirection: 'column',
          gap: 1.5,
          p: 2,
          minHeight: 0,
          overflowY: 'auto',
          background: '#fff',
          borderRight: '1px solid #CBD5E1',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography component="h1" variant="h6" sx={{ fontWeight: 700 }}>
            Weather-aware truck routing
          </Typography>
          {(demo || data?.demo) && (
            <>
              <Chip
                size="small"
                label="Demo data"
                sx={{ border: `2px solid ${LEVEL_COLORS['No Travel']}`, background: '#fff' }}
              />
              <Button size="small" onClick={leaveDemo}>
                Leave demo
              </Button>
            </>
          )}
        </Box>
        <TripPanel
          key={panelKey}
          ref={panel}
          status={plan.status}
          onSearch={search}
          demo={demo}
          onDemoChange={setDemo}
          fieldErrors={fieldErrors}
        />
        <Box
          sx={{
            flex: '1 1 auto',
            minHeight: 160,
            overflowY: 'auto',
            display: 'grid',
            gap: 1.5,
            alignContent: 'start',
          }}
        >
          {plan.isPending && (
            <>
              <Typography role="status" variant="body2">
                Finding routes
              </Typography>
              {[0, 1, 2].map((i) => (
                <Skeleton key={i} variant="rounded" height={84} />
              ))}
            </>
          )}
          {plan.isError && (
            <Box role="alert" sx={{ border: '2px solid #DC2626', borderRadius: 1, p: 1.5 }}>
              <Typography variant="body2">{plan.error.message}</Typography>
              <Button size="small" variant="outlined" sx={{ mt: 1 }} onClick={retry}>
                Retry
              </Button>
            </Box>
          )}
          {data && !plan.isPending && (
            <>
              <RecommendationBanner
                recommendation={data.recommendation}
                onRetry={retry}
                notes={data.notes}
                bestCoverage={
                  data.routes.length > 0
                    ? Math.max(...data.routes.map((r) => r.summary.coverage))
                    : undefined
                }
              />
              <RouteCards
                plan={data}
                selectedId={selectedId}
                hoveredId={hoveredId}
                onHover={setHoveredId}
                onSelect={select}
              />
              {checkpointRoute && (
                <CheckpointList key={checkpointRoute.id} route={checkpointRoute} />
              )}
            </>
          )}
          {plan.isIdle && (
            <Typography variant="body2" color="text.secondary">
              Enter a trip to compare three routes by weather risk.
            </Typography>
          )}
        </Box>
      </Box>
      <Box sx={{ minHeight: 0 }}>
        <Suspense fallback={<Typography sx={{ p: 2 }}>Loading map</Typography>}>
          <MapView
            routes={routes}
            recommendedId={data?.recommendation.recommended_id ?? null}
            selectedId={selectedId}
            hoveredId={hoveredId}
            onHover={setHoveredId}
            onSelect={select}
            heatmap={heatmap.data}
            metric={metric}
            hourStore={hourStore}
            fitTick={fitTick}
          />
        </Suspense>
      </Box>
      <Box>
        <Suspense fallback={null}>
          <ForecastBar
            key={data?.plan_id ?? 'none'}
            routes={routes}
            startUtc={data?.heatmap_start_utc ?? null}
            store={hourStore}
            metric={metric}
            onMetricChange={setMetric}
            partial={heatmap.data?.partial}
            heatmapStatus={heatmapStatus}
            onRetryHeatmap={() => void heatmap.refetch()}
          />
        </Suspense>
      </Box>
      <Box role="status" aria-live="polite" sx={visuallyHidden}>
        {data && !plan.isPending ? announcement(data) : ''}
      </Box>
    </Box>
  )
}

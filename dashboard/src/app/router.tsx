import { createBrowserRouter, Navigate, type RouteObject } from 'react-router-dom'
import EmptyState from '../components/EmptyState'
import Alerts from '../views/Alerts'
import Deck from '../views/Deck'
import LiveMap from '../views/LiveMap'
import Record from '../views/Record'
import Sensors from '../views/Sensors'
import Story from '../views/Story'
import RouteError from './RouteError'
import Shell from './Shell'

/**
 * Client routes. `/alerts` and `/sensors` are JSON endpoints on the same server and win over the
 * SPA fallback, so the views live at distinct paths.
 */
export const routes: RouteObject[] = [
  {
    path: '/',
    element: <Shell />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <Story /> },
      { path: 'map', element: <LiveMap /> },
      { path: 'alerts-why', element: <Alerts /> },
      { path: 'warnings-record', element: <Record /> },
      { path: 'sensors-sources', element: <Sensors /> },
      { path: 'story', element: <Navigate to="/" replace /> },
      { path: 'deck', element: <Deck /> },
      {
        path: '*',
        element: (
          <EmptyState title="That page does not exist">
            Use the navigation above to open the live map, the alerts, the record or the sensors.
          </EmptyState>
        ),
      },
    ],
  },
]

export const createAppRouter = () => createBrowserRouter(routes)

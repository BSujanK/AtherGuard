import { useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../data/api'
import { useMode, queryKeys } from '../data/hooks'
import EmptyState from './EmptyState'
import styles from './ViewFrame.module.css'

interface ViewFrameProps {
  title: string
  /** Where the panel sits: over the map it sits in the bottom-right corner, clear of the terrain. */
  placement?: 'top' | 'bottom-right'
}

/**
 * Shared page frame for the three views. It owns the states every view has to handle (loading,
 * API unreachable, no data) so the views only render once there is data to show; with data it renders nothing.
 */
export default function ViewFrame({ title, placement = 'top' }: ViewFrameProps) {
  const queryClient = useQueryClient()
  const mode = useMode()

  if (mode.isPending) {
    return (
      <div className={styles.frame} data-placement={placement}>
        <h1 className="sr-only">{title}</h1>
        <p className={styles.loading} role="status">
          Checking for data
        </p>
      </div>
    )
  }

  if (mode.isError) {
    const unreachable = !(mode.error instanceof ApiError) || mode.error.status === 0
    return (
      <div className={styles.frame} data-placement={placement}>
        <h1 className="sr-only">{title}</h1>
        <EmptyState
          title={unreachable ? 'Cannot reach the AetherGuard API' : 'The API returned an error'}
          action={
            <button type="button" onClick={() => void queryClient.invalidateQueries({ queryKey: queryKeys.mode })}>
              Try again
            </button>
          }
        >
          {mode.error.message} The dashboard keeps trying and will fill in as soon as the API answers.
        </EmptyState>
      </div>
    )
  }

  if (mode.data.mode === 'none') {
    return (
      <div className={styles.frame} data-placement={placement}>
        <h1 className="sr-only">{title}</h1>
        <EmptyState title="No data yet">
          There is no live run and no replay set to show. This view fills in on its own as soon as one lands.
        </EmptyState>
      </div>
    )
  }

  return null
}

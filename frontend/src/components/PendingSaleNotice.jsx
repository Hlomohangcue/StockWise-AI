import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { useSalesSubmission } from './SalesSubmissionContext.js'

export default function PendingSaleNotice() {
  const navigate = useNavigate()
  const { user } = useAuth()
  const {
    pendingSale,
    storageError,
    submitting,
    replayPendingSale,
    clearConflictedSale,
  } = useSalesSubmission()
  const [replayError, setReplayError] = useState('')
  const [reviewConfirmed, setReviewConfirmed] = useState(false)

  if (storageError) {
    return (
      <section className="sale-recovery notice-error" role="alert" aria-labelledby="sale-recovery-heading">
        <h2 id="sale-recovery-heading">Sale recovery is unavailable</h2>
        <p>{storageError}</p>
        <p>Do not start another sale until this browser’s saved recovery state is available.</p>
      </section>
    )
  }
  if (!pendingSale) return null

  const sameOwner = user?.role === 'owner' && user.user_id === pendingSale.ownerUserId
  const isConflict = pendingSale.status === 'conflict'

  if (!sameOwner) {
    return (
      <section className="sale-recovery notice-error" role="alert" aria-labelledby="sale-recovery-heading">
        <h2 id="sale-recovery-heading">Sale recovery requires the original owner</h2>
        <p>
          This unresolved sale is bound to its original user. Another account cannot replay, clear,
          or take over this request. Do not clear this browser’s recovery marker or start another
          sale from this profile.
        </p>
        <p>
          If ownership was transferred, the current owner may need to restore the original user’s
          owner role through the existing audited transfer process. If that is possible, the
          original user can sign in and explicitly replay the exact saved request and key. This
          may not be possible and does not guarantee that every in-flight request has settled.
        </p>
        <p>
          If ownership cannot be restored or the outcome remains uncertain, leave the marker intact
          and contact your administrator or support.
        </p>
      </section>
    )
  }

  async function replay() {
    setReplayError('')
    try {
      const outcome = await replayPendingSale()
      if (outcome.kind === 'busy') {
        setReplayError('Another tab is resolving this sale. Wait for it to finish, then refresh this page.')
      } else if (outcome.kind === 'blocked') {
        setReplayError('This sale cannot be replayed from the current browser state.')
      } else {
        navigate(`/app/sales/${outcome.result.id}`, { replace: true })
      }
    } catch (error) {
      setReplayError(error?.detail || error?.message || 'The sale outcome remains unresolved.')
    }
  }

  async function clearAfterReview() {
    setReplayError('')
    try {
      const cleared = await clearConflictedSale()
      if (!cleared) {
        setReplayError('The conflict marker could not be cleared because another tab is resolving it or the marker changed.')
      }
      else setReviewConfirmed(false)
    } catch (error) {
      setReplayError(error?.message || 'The conflict marker could not be cleared.')
    }
  }

  return (
    <section className="sale-recovery" aria-labelledby="sale-recovery-heading">
      <h2 id="sale-recovery-heading">
        {isConflict ? 'Sale needs manual review' : 'Sale submission needs confirmation'}
      </h2>
      {isConflict ? (
        <>
          <p>
            The server reports that this key is already associated with a different payload.
            No replacement sale will be submitted automatically.
          </p>
          <p>
            Review the history before clearing this browser block. Clearing it does not change
            server records and may permit a duplicate if the earlier sale was recorded.
          </p>
          <Link className="secondary-button button-link" to="/app/sales">Review sales history</Link>
          <div className="sale-recovery-confirm">
            <label>
              <input
                type="checkbox"
                checked={reviewConfirmed}
                onChange={(event) => setReviewConfirmed(event.target.checked)}
                disabled={submitting}
              />
              I reviewed the sales history and resolved the conflicting request.
            </label>
            <button
              className="danger-button"
              type="button"
              disabled={!reviewConfirmed || submitting}
              onClick={clearAfterReview}
            >
              Clear local recovery block
            </button>
          </div>
        </>
      ) : (
        <>
          <p>
            An earlier sale request may already have reached the server. This exact request and
            its idempotency key are saved for recovery. Do not edit it or start another sale.
          </p>
          <ul>
            {pendingSale.payload.items.map((item, index) => (
              <li key={`${item.product_id}-${index}`}>
                Product {item.product_id}: {item.quantity} at LSL {item.unit_price}
              </li>
            ))}
          </ul>
          {pendingSale.payload.reference && <p>Reference: {pendingSale.payload.reference}</p>}
          <button
            className="primary-button"
            type="button"
            onClick={replay}
            disabled={submitting}
          >
            {submitting ? 'Resolving sale…' : 'Replay this exact sale'}
          </button>
        </>
      )}
      {replayError && <p className="catalogue-error" role="alert">{replayError}</p>}
    </section>
  )
}

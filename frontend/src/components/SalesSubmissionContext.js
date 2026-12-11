import { createContext, useContext } from 'react'

export const SalesSubmissionContext = createContext(null)

export function useSalesSubmission() {
  const value = useContext(SalesSubmissionContext)
  if (!value) throw new Error('useSalesSubmission must be used within SalesSubmissionProvider.')
  return value
}

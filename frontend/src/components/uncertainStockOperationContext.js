import { createContext, useContext } from 'react'

export const UncertainStockOperationContext = createContext(null)

export function useUncertainStockOperations() {
  const context = useContext(UncertainStockOperationContext)
  if (!context) {
    throw new Error('useUncertainStockOperations must be used within its provider.')
  }
  return context
}

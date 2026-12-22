import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../services/api/client'

export function useApiData<T>(loader: (signal: AbortSignal) => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision((value) => value + 1), [])
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    loader(controller.signal).then((result) => {
      if (!controller.signal.aborted) setData(result)
    }).catch((cause: unknown) => {
      if (controller.signal.aborted) return
      setError(cause instanceof ApiError ? `${cause.message} (${cause.code})` : cause instanceof Error ? cause.message : 'Unable to reach the backend.')
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
    // Dependencies are intentionally supplied by each page's stable resource keys.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, revision])
  return { data, loading, error, refresh }
}

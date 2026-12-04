import { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage } from '../services/api'

/** Loads data from an async function; returns {data, loading, error, reload, setData}. */
export function useApi(fn, deps = [], { enabled = true } = {}) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(enabled)
  const [error, setError] = useState(null)
  const fnRef = useRef(fn)
  fnRef.current = fn

  const reload = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const d = await fnRef.current()
      setData(d)
      return d
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (enabled) reload()
    else setLoading(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, enabled])

  return { data, loading, error, reload, setData }
}

/** Wraps a mutation: returns [run, {loading, error}] and surfaces readable errors. */
export function useAction(fn) {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const run = useCallback(async (...args) => {
    setLoading(true)
    setError(null)
    try {
      return await fn(...args)
    } catch (e) {
      setError(errorMessage(e))
      throw e
    } finally {
      setLoading(false)
    }
  }, [fn])
  return [run, { loading, error, setError }]
}

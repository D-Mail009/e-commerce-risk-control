import { onMounted, onUnmounted, watch } from 'vue'

export function usePolling(fn, { intervalMs, enabled }) {
  let timer, inFlight = false, pending = false, alive = false
  function stop() {
    clearInterval(timer)
  }
  async function triggerNow(queue = true) {
    if (inFlight) {
      if (queue) pending = true
      return
    }
    inFlight = true
    try {
      await fn()
    } finally {
      inFlight = false
      if (pending && alive) {
        pending = false
        await triggerNow()
      }
    }
  }
  function start() {
    stop()
    if (alive && enabled.value && intervalMs.value > 0 && !document.hidden) {
      timer = setInterval(() => triggerNow(false), intervalMs.value)
    }
  }
  onMounted(() => {
    alive = true
    start()
    document.addEventListener('visibilitychange', start)
  })
  watch([intervalMs, enabled], start)
  onUnmounted(() => {
    alive = false
    stop()
    document.removeEventListener('visibilitychange', start)
  })
  return { start, stop, triggerNow }
}

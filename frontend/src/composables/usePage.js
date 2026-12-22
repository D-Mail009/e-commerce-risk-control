import { ref } from 'vue'

// 查询条件在点击查询时冻结，翻页和重试沿用本次查询。
export function usePage(fetchPage) {
  const data = ref({ list: [], total: 0, page: 1, page_size: 20 })
  const loading = ref(false)
  const failed = ref(false)
  let query = {}
  let revision = 0
  async function load(page = 1, pageSize = data.value.page_size) {
    const current = ++revision
    loading.value = true
    failed.value = false
    try {
      const result = await fetchPage({ ...query, page, page_size: pageSize })
      if (current !== revision) return
      if (!result.list.length && page > 1) return load(Math.max(1, Math.ceil(result.total / pageSize)), pageSize)
      data.value = result
    } catch {
      if (current === revision) failed.value = true
    } finally {
      if (current === revision) loading.value = false
    }
  }
  function search(filters = {}) {
    query = Object.fromEntries(Object.entries(filters).filter(([, v]) => v !== '' && v != null))
    return load()
  }
  return { data, loading, failed, search, load, refresh: () => load(data.value.page) }
}

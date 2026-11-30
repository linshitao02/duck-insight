import { computed, ref } from 'vue'
import { listDomains } from '@/api'

// 全局响应式缓存：已启用的业务域列表（供全站所有业务域/分类下拉共用）
const enabledDomains = ref([])
let loaded = false
let inflight = null

export async function ensureDomains(force = false) {
  if (loaded && !force) return enabledDomains.value
  if (inflight && !force) return inflight
  inflight = listDomains({ enabled_only: 1 })
    .then((res) => {
      enabledDomains.value = Array.isArray(res?.data) ? res.data : []
      loaded = true
      return enabledDomains.value
    })
    .catch(() => enabledDomains.value)
    .finally(() => {
      inflight = null
    })
  return inflight
}

export function invalidateDomains() {
  loaded = false
  return ensureDomains(true)
}

/**
 * 在页面中复用已配置的业务域列表：
 * - domainList: 已启用业务域完整对象 [{ id, code, name, caliber_presets, ... }]
 * - domainNames: 已启用业务域名称数组 ['电商交易', '售后风控', ...]
 * - mergeWithExisting(extraList): 合并筛选/历史值（保证已停用或历史数据仍可见）
 */
export function useDomainOptions() {
  const domainNames = computed(() => enabledDomains.value.map((d) => d.name).filter(Boolean))

  const mergeWithExisting = (extra = []) => {
    const s = new Set(domainNames.value)
    for (const v of extra || []) {
      const t = (v || '').trim()
      if (t) s.add(t)
    }
    return Array.from(s)
  }

  return {
    domainList: enabledDomains,
    domainNames,
    ensureDomains,
    invalidateDomains,
    mergeWithExisting,
  }
}

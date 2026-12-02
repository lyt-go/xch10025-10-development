import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, DeliveryResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export async function loadPhotoDelivery(photoId: number | string): Promise<DeliveryResult> {
  const response = await request(`/api/photo-pickup/photo/${photoId}/delivery`)
  if (!response.ok) throw new Error('影像交付状态读取失败')
  return await response.json()
}

export async function loadOutputDelivery(outputId: number | string): Promise<DeliveryResult> {
  const response = await request(`/api/photo-pickup/output/${outputId}/delivery`)
  if (!response.ok) throw new Error('稿件交付状态读取失败')
  return await response.json()
}

export async function claimPhoto(
  photoId: number | string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/photo-pickup/photo/${photoId}/claim`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function closePhotoGrant(
  photoId: number | string,
  grantNo: string,
): Promise<ActionResult> {
  const response = await request(`/api/photo_archive/${photoId}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action: '关闭取件授权', values: { 授权编号: grantNo } }),
  })
  return await response.json()
}

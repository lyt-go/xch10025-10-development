/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
  // 有值表示该模块提供“原片交付/取件”面板，取值为交付核对的入口类型。
  pickupPanel?: 'photo' | 'output' | 'grant' | 'evidence'
}

export type DeliveryPhoto = {
  片号: string
  拍摄对象?: string
  实际交付: boolean
  交付状态: string
  取件号: string[]
  授权: {
    授权编号: string
    状态: string
    合作方: string
    授权用途: string
    关联稿件?: string
    取件: { 取件号: string; 领取人: string; 领取时间: string }[]
  }[]
}

export type DeliveryResult = {
  入口: string
  片号?: string
  拍摄对象?: string
  稿件编号?: string
  成果标题?: string
  实际交付?: boolean
  交付状态?: string
  取件号?: string[]
  授权?: DeliveryPhoto['授权']
  片?: DeliveryPhoto[]
  已交付片号?: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

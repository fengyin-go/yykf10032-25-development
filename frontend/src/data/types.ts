/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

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
  metrics: string[]
  /** 需要在执行动作时补录数值的动作（如换表凭据补录起读）。 */
  actionFields?: Record<string, string[]>
  /** 后端计算返回的核对列：表格与详情展示，登记表单不渲染、不要求手填。 */
  computedFields?: string[]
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

export type FinanceCheckItem = {
  id: number
  设备编号: string
  统计区间: string
  起读确认状态: string
  实用度数: string | number
  可结转: boolean
  结转状态: string
  说明: string
}

export type FinanceCheckResult = {
  统计区间: string
  可结转条数: number
  待补起读条数: number
  items: FinanceCheckItem[]
}

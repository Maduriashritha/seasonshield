import {addDays, dateKey, parseDay, type Context} from './demo'

export const farmPlace = (farm: Context) => [farm.village, farm.district].filter(Boolean).join(', ')
export const scenarioData = [
  {name:'Normal monsoon', concern:'Routine monitoring', reason:'Rain arrives within the assumed planting window.', timing:'Keep the planned date if the seedbed is ready.', variety:'Compare locally approved standard-duration varieties.', irrigation:'Monitor soil moisture before using supplemental water.', tradeoff:'An on-time onset does not rule out a later dry spell.'},
  {name:'Delayed monsoon', concern:'Establishment concern', reason:'Rain starts later than assumed, leaving less time for establishment.', timing:'Test a later date; sow only once seedbed moisture is adequate.', variety:'Check whether a locally approved shorter-duration variety fits the remaining window.', irrigation:'Confirm access before relying on pre-sowing irrigation.', tradeoff:'Waiting can improve establishment conditions but shorten the growing window.'},
  {name:'Extended dry spell', concern:'Moisture stress concern', reason:'A prolonged rain-free period overlaps a moisture-sensitive stage.', timing:'If unsown, test moving establishment away from the assumed dry window.', variety:'Compare locally recommended varieties for water-limited conditions.', irrigation:'Prioritize sensitive stages and check shared-water access.', tradeoff:'Additional irrigation can increase demand and cost; neither is known without inputs.'},
  {name:'Excess rainfall', concern:'Waterlogging concern', reason:'Heavy rainfall is assumed near establishment, increasing drainage concerns.', timing:'If unsown, check field access and drainage before setting a date.', variety:'Check local guidance for varieties suited to periodically wet fields.', irrigation:'Reassess planned irrigation after checking soil moisture and outlets.', tradeoff:'Waiting may protect the seedbed but leaves fewer workable field days.'},
] as const
export type Scenario = typeof scenarioData[number]
export type PlanEntry = {
  id:string; at:string; source:'Farm entry'|'Simulation'|'FastAPI forecast'|'Plan revision'
  title:string; change:string; reason:string; action:string; issued?:string; risk?:string
}
export type SeasonPlan = {original:Context; current:Context; option?:string; entries:PlanEntry[]}
export function startPlan(farm:Context): SeasonPlan {
  const at = new Date().toISOString()
  return {original:farm,current:farm,entries:[{id:at,at,source:'Farm entry',title:'Original farm plan saved',change:'Planting details recorded.',reason:'This is the baseline for comparing later options.',action:'Compare an alternative or review the outlook.'}]}
}
export function simulatePlan(plan:SeasonPlan, scenario:Scenario): SeasonPlan {
  const at = new Date().toISOString()
  const previous = plan.entries.find(entry=>entry.source==='Simulation')?.title ?? 'No previous simulation'
  return {...plan,entries:[{id:at,at,source:'Simulation',title:scenario.name,change:`${previous} → ${scenario.concern}.`,reason:scenario.reason,action:scenario.timing},...plan.entries]}
}
export function laterSowing(day: string, days:number) { return dateKey(addDays(parseDay(day),days)) }
export function irrigationVolume(acres:number, mm:number) { return acres * 4046.8564224 * mm / 1000 }
export const sameFarm = (a:Context,b:Context) => a.district===b.district && a.village===b.village && a.latitude===b.latitude && a.longitude===b.longitude && a.crop===b.crop

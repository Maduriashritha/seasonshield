export const districts = [
  { name: 'Nalgonda', lat: '17.0575', lon: '79.2684', shift: 0 },
  { name: 'Warangal', lat: '17.9689', lon: '79.5941', shift: -2 },
  { name: 'Karimnagar', lat: '18.4386', lon: '79.1288', shift: -1 },
  { name: 'Khammam', lat: '17.2473', lon: '80.1514', shift: 2 },
  { name: 'Nizamabad', lat: '18.6725', lon: '78.0941', shift: 1 },
]
export const crops = ['Rice', 'Cotton', 'Maize']
export const seasons = ['Kharif', 'Rabi', 'Summer']
export const addDays = (date: Date, days: number) => {
  const result = new Date(date)
  result.setDate(result.getDate() + days)
  return result
}
export const dateKey = (date: Date) => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
export const formatDay = (date: Date) => date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
export const parseDay = (day: string) => new Date(`${day}T12:00:00`)
export type Context = {
  district: string; crop: string; sowing: string; season: string
  village?: string; latitude?: string; longitude?: string
  acreage?: string; water?: string; sharedWater?: boolean
}
export const sampleWeather = (district: string, now: Date, count = 7) => {
  const shift = districts.find(entry => entry.name === district)?.shift ?? 0
  return Array.from({length: count}, (_, i) => {
    const day = i - Math.floor(count / 2)
    const slot = ((day + 3) % 7 + 7) % 7
    return {
      date: addDays(now, day), forecast: day > 0,
      max: [29, 31, 30, 33, 32, 34, 32][slot] + shift,
      min: [22, 23, 22, 24, 23, 25, 23][slot] + shift,
      rain: Math.max(0, [4, 11, 6, 17, 9, 3, 12][slot] - shift),
      humidity: [71, 76, 74, 68, 70, 66, 73][slot] - shift,
    }
  })
}
const stageEnds: Record<string, number[]> = { Rice: [12, 49, 79, 107, 122], Cotton: [14, 53, 100, 143, 165], Maize: [9, 40, 67, 94, 112] }
export const getStages = (context: Context, now: Date) => {
  const sowing = parseDay(context.sowing)
  const day = Math.round((parseDay(dateKey(now)).getTime() - sowing.getTime()) / 86400000)
  const ends = stageEnds[context.crop] ?? stageEnds.Rice
  return ['Germination', 'Vegetative', 'Reproductive', 'Maturity', 'Harvest'].map((name, i) => {
    const start = ends[i - 1] ?? 0
    const end = ends[i]
    return {
      name, day, start, end, startDate: addDays(sowing, start), endDate: addDays(sowing, end - 1),
      status: day >= end ? 'Complete' : day >= start ? 'Current' : 'Upcoming',
      sensitive: ['Seedbed moisture', 'Extended dry periods', 'Heat and water stress', 'Prolonged wet conditions', 'Rain during harvest'][i],
    }
  })
}
export const getAlerts = (context: Context, now: Date) => {
  const days = sampleWeather(context.district, now)
  const today = days[3]
  const peak = days.slice(4).reduce((a, b) => a.max > b.max ? a : b)
  return [
    ...(today.rain >= 15 ? [{ id: 'rain', icon: 'rain', severity: 'Moderate', title: 'Wet field conditions', event: 'Sample rainfall', date: today.date, explanation: `The demonstration series shows ${today.rain} mm of rain near ${context.district}. Low-lying field areas may hold water longer.`, action: 'Check field outlets and inspect low-lying areas for standing water.' }] : []),
    { id: 'heat', icon: 'sun', severity: 'Informational', title: 'Warmer afternoons ahead', event: 'Sample temperature', date: peak.date, explanation: `The illustrative outlook reaches ${peak.max}°C near ${context.district}. Check local conditions before making field decisions.`, action: 'Monitor soil moisture and verify the local forecast before scheduling irrigation.' },
  ]
}

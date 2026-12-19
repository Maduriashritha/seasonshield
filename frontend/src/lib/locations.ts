/**
 * Canonical Telangana district name normalization bridging:
 *   - V1 GET /districts (IMD CSV names, UPPERCASE with abbreviations)
 *   - V2 GET /api/v2/geo/villages (LGD shapefile names, 33 districts)
 *
 * Verified directly against backend/data/v2/seasonshield_v2.db (10,455 villages).
 * Never substitutes a different district or hardcoded Nalgonda coordinates.
 */

export const IMD_TO_LGD_DISTRICT: Record<string, string> = {
  'B. KOTHAGUDEM': 'BHADRADRI KOTHAGUDEM',
  'J. BHUPALPALLY': 'JAYASHANKAR BHUPALPALLI',
  'JANGAON': 'JANGOAN',
  'KUMARAM BHEEM': 'KUMURAM BHEEM',
  'M. MALKAJGIRI': 'MEDCHAL_MALKAJGIRI',
  'MEDCHAL-MALKAJGIRI': 'MEDCHAL_MALKAJGIRI',
  'MEDCHAL MALKAJGIRI': 'MEDCHAL_MALKAJGIRI',
  'PEDDAPALLE': 'PEDDAPALLI',
  'RANGAREDDY': 'RANGA REDDY',
  'Y. BHUVANAGIRI': 'YADADRI BHUVANAGIRI',
}

export function normalizeDistrictKey(raw: string): string {
  return raw.trim().toUpperCase()
}

export function toLgdDistrictName(raw: string): string {
  const key = normalizeDistrictKey(raw)
  return IMD_TO_LGD_DISTRICT[key] ?? key
}

export function matchDistrictOption(raw: string, options: string[]): string {
  const target = normalizeDistrictKey(raw)
  const targetLgd = toLgdDistrictName(raw)
  const exact = options.find(o => normalizeDistrictKey(o) === target)
  if (exact) return exact
  const byLgd = options.find(o => toLgdDistrictName(o) === targetLgd)
  if (byLgd) return byLgd
  return raw
}

export function districtsEqual(a: string | undefined, b: string | undefined): boolean {
  if (!a || !b) return false
  return toLgdDistrictName(a) === toLgdDistrictName(b)
}

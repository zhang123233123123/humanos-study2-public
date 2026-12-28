import { createHash, timingSafeEqual } from 'node:crypto'
import { cookies } from 'next/headers'

// Researcher access: the original single private link, plus named researcher links.
export const PART_A_COOKIE = 'humanos_parta_access'
// Participant entry link (decides the order of the two task sets) and participant session.
export const PART_A_ENTRY_COOKIE = 'humanos_parta_entry'
export const PART_A_SESSION_COOKIE = 'humanos_parta_session'

const TOKEN = /^[A-Za-z0-9_-]{43,128}$/

function sameHash(token: string, expected: string) {
  return (
    /^[a-f0-9]{64}$/.test(expected) &&
    timingSafeEqual(
      createHash('sha256').update(token).digest(),
      Buffer.from(expected, 'hex'),
    )
  )
}

// "name:hash,name:hash" from the environment.
function pairs(value: string | undefined): [string, string][] {
  return (value || '')
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean)
    .map((x) => x.split(':') as [string, string])
    .filter((p) => p.length === 2)
}

function enabled() {
  return process.env.HUMANOS_PARTA_MODE === '1'
}

export function researcherFor(token: string | undefined): string | null {
  if (!enabled() || !token || !TOKEN.test(token)) return null
  const legacy = process.env.HUMANOS_PARTA_LINK_HASH || ''
  const legacyActor = process.env.HUMANOS_PARTA_LINK_ACTOR || ''
  if (sameHash(token, legacy) && /^parta_link_[a-f0-9]{32}$/.test(legacyActor))
    return legacyActor
  for (const [name, hash] of pairs(process.env.HUMANOS_PARTA_RESEARCHER_LINKS))
    if (/^[A-Za-z0-9_-]{1,32}$/.test(name) && sameHash(token, hash))
      return 'parta_researcher:' + name
  return null
}

export function validPartALink(token: string | undefined): boolean {
  return researcherFor(token) !== null
}

export function entryFor(token: string | undefined): '1' | '2' | null {
  if (!enabled() || !token || !TOKEN.test(token)) return null
  for (const [entry, hash] of pairs(process.env.HUMANOS_PARTA_ENTRY_LINKS))
    if ((entry === '1' || entry === '2') && sameHash(token, hash)) return entry
  return null
}

// Researcher access is switched off for the remote study: researcher API paths get no identity, even if an
// old researcher cookie is still in the browser.
export function getPartAActor(): string | null {
  return null
}

// A participant with a session is identified only by the hash of their own secret session token.
export function getParticipantActor(): string | null {
  if (!enabled()) return null
  const session = cookies().get(PART_A_SESSION_COOKIE)?.value
  if (session && TOKEN.test(session))
    return 'parta_session:' + createHash('sha256').update(session).digest('hex')
  const entry = entryFor(cookies().get(PART_A_ENTRY_COOKIE)?.value)
  return entry ? 'parta_entry:' + entry : null
}

import { getParticipantActor } from '@/lib/server/part-a-access'
import ParticipantApp from '@/components/part-a/participant-app'

export const dynamic = 'force-dynamic'
export const metadata = {
  robots: { index: false, follow: false },
  referrer: 'no-referrer' as const,
}

export default async function PartASessionPage() {
  if (process.env.HUMANOS_PARTA_MODE !== '1' || !getParticipantActor())
    return (
      <main className="min-h-screen bg-white p-12 text-slate-900">
        <h1 className="text-2xl font-bold">HumanOS 研究</h1>
        <p className="mt-4">请使用研究者发给你的链接进入。</p>
      </main>
    )
  return <ParticipantApp />
}

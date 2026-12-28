export const dynamic = 'force-dynamic'
export const metadata = {
  robots: { index: false, follow: false },
  referrer: 'no-referrer' as const,
}

// The researcher page is switched off for the remote study: consent is signed separately, interviews are
// transcribed, and a failed round continues without a researcher. Data stays in the database and the md records.
export default function PartAPage() {
  return (
    <main className="min-h-screen bg-white p-12 text-slate-900">
      <h1 className="text-2xl font-bold">HumanOS 研究</h1>
      <p className="mt-4">请使用研究者发给你的参与者链接进入。</p>
    </main>
  )
}

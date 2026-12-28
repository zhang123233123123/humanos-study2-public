import { notFound } from 'next/navigation'
import { Study2App } from '@/components/study2/app'

export const dynamic = 'force-dynamic'
export default function Page() {
  if (process.env.HUMANOS_STUDY2_ENABLED !== '1') notFound()
  return <Study2App />
}

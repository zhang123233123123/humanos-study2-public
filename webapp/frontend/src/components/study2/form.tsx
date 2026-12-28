'use client'
import type { ComponentProps } from 'react'

export function StudyForm({
  busy,
  children,
  ...props
}: ComponentProps<'form'> & { busy: boolean }) {
  return (
    <form {...props} aria-busy={busy}>
      <fieldset className="s2-form-fields" disabled={busy}>
        {children}
      </fieldset>
    </form>
  )
}

'use client'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent, MouseEvent } from 'react'

// Track each mounted form separately: saving one form must not mark another as saved.
export function useUnsavedForms() {
  const changes = useRef(new Map<HTMLFormElement, number>())
  const actionForm = useRef<HTMLFormElement | null>(null)
  const sequence = useRef(0)
  const [hasChanges, setHasChanges] = useState(false)
  const mark = useCallback((form: HTMLFormElement | null) => {
    if (!form) return
    changes.current.set(form, ++sequence.current)
    setHasChanges(true)
  }, [])
  const confirmLeave = useCallback(() => {
    if (
      changes.current.size &&
      !window.confirm(
        '当前有未保存的输入。离开后这些输入会丢失。确定放弃修改并继续吗？',
      )
    )
      return false
    changes.current.clear()
    setHasChanges(false)
    return true
  }, [])
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (!changes.current.size) return
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [])
  const captureSubmission = useCallback(() => {
    const form = actionForm.current
    return form ? { form, version: changes.current.get(form) } : null
  }, [])
  const acknowledgeSubmission = useCallback(
    (submission: { form: HTMLFormElement; version?: number } | null) => {
      if (
        submission &&
        changes.current.get(submission.form) === submission.version
      ) {
        changes.current.delete(submission.form)
        setHasChanges(changes.current.size > 0)
      }
    },
    [],
  )
  return {
    hasChanges,
    confirmLeave,
    onChangeCapture: (event: FormEvent<HTMLDivElement>) => {
      if (event.target instanceof HTMLElement)
        mark(event.target.closest('form'))
    },
    onSubmitCapture: (event: FormEvent<HTMLDivElement>) => {
      if (event.target instanceof HTMLFormElement)
        actionForm.current = event.target
    },
    onClickCapture: (event: MouseEvent<HTMLDivElement>) => {
      if (!(event.target instanceof Element)) return
      actionForm.current = event.target.closest('form')
      const button = event.target.closest('button')
      // Adding/removing rows changes form state without firing an input change.
      if (button?.type === 'button') mark(button.closest('form'))
      const link = event.target.closest('a')
      if (
        link &&
        link.href &&
        !link.download &&
        link.target !== '_blank' &&
        !confirmLeave()
      ) {
        event.preventDefault()
        event.stopPropagation()
      }
    },
    captureSubmission,
    acknowledgeSubmission,
  }
}

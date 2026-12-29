import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'

configure({ asyncUtilTimeout: 4000 }) // the default second is too short for a lazily loaded view on a busy machine

beforeEach(() => {
  window.sessionStorage.clear()
})

afterEach(() => {
  cleanup()
})

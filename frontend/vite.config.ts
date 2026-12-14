/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    env: { TZ: 'America/Chicago' }, // fixed zone so DST tests are deterministic
    setupFiles: ['./src/setupTests.ts'],
    css: false,
  },
})

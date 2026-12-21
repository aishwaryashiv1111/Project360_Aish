import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    environment: 'node',
    include: ['tests/**/*.test.js'],
    // junit.xml and coverage-summary.json are read by the company pipeline's test report.
    reporters: ['default', 'junit'],
    outputFile: { junit: 'junit.xml' },
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{js,jsx}'],
      reporter: ['text-summary', 'json-summary'],
      // No thresholds: only the pure helpers have unit tests so far (see the report in the pull request).
    },
  },
})

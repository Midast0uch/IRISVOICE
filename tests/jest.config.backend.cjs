/** @type {import('jest').Config} */
module.exports = {
  // This config lives in tests/, so point rootDir back at the repo root.
  rootDir: '..',
  testEnvironment: 'node',
  transform: {
    '^.+\\.js$': [
      'babel-jest',
      {
        presets: [['@babel/preset-env', { targets: { node: 'current' } }]],
      },
    ],
  },
  moduleNameMapper: {
    '^(\\.{1,2}/.*)\\.js$': '$1',
    '^@/(.*)$': '<rootDir>/$1',
  },
  testMatch: [
    '**/tests/**/*.test.js',
  ],
  testTimeout: 180000, // 3 minutes for model loading tests
  verbose: true,
};

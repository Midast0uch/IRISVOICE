// Combined root config: runs both backend (tests/) and frontend (tests/frontend/) suites.
// References sub-configs for each environment.
/** @type {import('jest').Config} */
export default {
  projects: [
    '<rootDir>/tests/jest.config.backend.cjs',
    '<rootDir>/tests/jest.config.frontend.cjs',
  ],
};

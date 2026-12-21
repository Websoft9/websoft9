import { expect, test } from '@playwright/test'

import {
    API_REQUEST_TIMEOUT_MS,
    LIFECYCLE_REQUEST_TIMEOUT_MS,
    getApiRequestTimeoutMs,
} from '../../src/shared/connection/request-timeout'

test('lifecycle actions get the extended timeout', () => {
    for (const path of [
        '/api/apps/wordpress-abc/start',
        '/api/apps/wordpress-abc/stop',
        '/api/apps/wordpress-abc/restart',
        '/api/compose-apps/custom-abc/start',
        '/api/compose-apps/custom-abc/stop',
        '/api/compose-apps/custom-abc/restart',
    ]) {
        expect(getApiRequestTimeoutMs(path)).toBe(LIFECYCLE_REQUEST_TIMEOUT_MS)
    }
})

test('other API paths keep the short timeout', () => {
    for (const path of [
        '/api/apps',
        '/api/apps/wordpress-abc',
        '/api/apps/wordpress-abc/start/extra',
        '/api/apps/wordpress-abc/redeploy',
        '/api/compose-apps/custom-abc/redeploy',
        '/media/json/app-store-manifest_zh.json',
        null,
    ]) {
        expect(getApiRequestTimeoutMs(path)).toBe(API_REQUEST_TIMEOUT_MS)
    }
})

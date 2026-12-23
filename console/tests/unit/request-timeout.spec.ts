import { expect, test } from '@playwright/test'

import {
    API_REQUEST_TIMEOUT_MS,
    LIFECYCLE_REQUEST_TIMEOUT_MS,
    LONG_RUNNING_REQUEST_TIMEOUT_MS,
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

test('long-running operations get the long timeout', () => {
    for (const path of [
        '/api/apps/wordpress-abc/redeploy',
        '/api/apps/wordpress-abc/uninstall',
        '/api/apps/wordpress-abc/remove',
        '/api/apps/wordpress-abc/error/remove',
        '/api/compose-apps/custom-abc/redeploy',
        '/api/compose-apps/custom-abc/content',
        '/api/compose-apps/custom-abc',
        '/api/apps/wordpress-abc/access/ports',
        '/api/apps/wordpress-abc/access/domains',
        '/api/apps/wordpress-abc/access/domains/123',
        '/api/apps/wordpress-abc/access/root-url',
        '/api/apps/wordpress-abc/access/certificates/letsencrypt',
        '/api/apps/wordpress-abc/access/certificates/custom',
        '/api/settings/platform_gateway/apply',
        '/api/settings/platform_gateway/apply-letsencrypt-cert',
        '/api/settings/platform_gateway/generate-self-signed-cert',
        '/api/settings/platform_gateway/upload-cert',
        '/api/backup/wordpress-abc',
        '/api/backup/snapshots/snapshot-1',
        '/api/backup/restore/wordpress-abc/snapshot-1',
    ]) {
        expect(getApiRequestTimeoutMs(path)).toBe(LONG_RUNNING_REQUEST_TIMEOUT_MS)
    }
})

test('other API paths keep the short timeout', () => {
    for (const path of [
        '/api/apps',
        '/api/apps/wordpress-abc',
        '/api/apps/wordpress-abc/start/extra',
        '/api/apps/wordpress-abc/redeploy/extra',
        '/api/apps/wordpress-abc/access/ports/extra',
        '/api/compose-apps/custom-abc/redeploy/extra',
        '/media/json/app-store-manifest_zh.json',
        null,
    ]) {
        expect(getApiRequestTimeoutMs(path)).toBe(API_REQUEST_TIMEOUT_MS)
    }
})

import { expect, test } from '@playwright/test'

import { mergeMyAppSummaryIntoDetail, usesServiceAccessTables, type MyApp } from '../../src/features/my-apps/use-my-apps'

const summary: MyApp = {
    app_id: 'test-instance', app_official: true, proxy_enabled: false, status: 2,
    has_access: null, has_databases: false, has_service_access: false,
}

test('stream snapshots update runtime status without overwriting detail access capability', () => {
    const detail = { ...summary, status: 1, has_access: true, has_databases: true, has_service_access: true }
    expect(mergeMyAppSummaryIntoDetail(detail, summary)).toMatchObject({
        status: 2, has_access: true, has_databases: true, has_service_access: true,
    })
})

test('stream snapshots cannot override an explicit no-access decision', () => {
    expect(mergeMyAppSummaryIntoDetail({ ...summary, has_access: false }, summary).has_access).toBe(false)
})

test('legacy database declarations keep the legacy access layout', () => {
    const detail = { ...summary, app_name: 'phpmyadmin', has_databases: true, proxy_enabled: true }
    expect(usesServiceAccessTables(detail)).toBe(false)
    expect(usesServiceAccessTables({ ...detail, has_access: true })).toBe(true)
    expect(usesServiceAccessTables({ ...detail, has_service_access: true })).toBe(true)
    expect(usesServiceAccessTables({ ...detail, has_access: false, has_service_access: true })).toBe(false)
})
import { expect, test } from '@playwright/test'

import { QueryClient } from '@tanstack/react-query'
import { loadDetailWithSnapshots, mergeMyAppSummaryIntoDetail, updateDetailFromSnapshot, usesServiceAccessTables, type MyApp } from '../../src/features/my-apps/use-my-apps'

const summary: MyApp = {
    app_id: 'test-instance', app_official: true, proxy_enabled: false, status: 2,
    has_access: null, has_databases: false, has_service_access: false,
}

test('latest stream state survives a delayed invalidated detail response', async () => {
    const client = new QueryClient()
    const key = ['my-app-detail', summary.app_id, 'zh']
    client.setQueryData(key, summary)
    await client.invalidateQueries({ queryKey: key })
    const request = client.fetchQuery({
        queryKey: key,
        queryFn: () => loadDetailWithSnapshots(client, key, async () => ({ ...summary, has_access: true })),
    })
    updateDetailFromSnapshot(client, { ...summary, status: 3 }, 'zh')
    updateDetailFromSnapshot(client, { ...summary, status: 1 }, 'zh')
    await request
    expect(client.getQueryData(key)).toMatchObject({ status: 1, has_access: true })
    client.clear()
})

test('stream status updates preserve the original detail timestamp and invalidation', async () => {
    const client = new QueryClient()
    const key = ['my-app-detail', summary.app_id, 'zh']
    updateDetailFromSnapshot(client, summary, 'zh')
    expect(client.getQueryState(key)).toBeUndefined()
    client.setQueryData(key, { ...summary, status: 1 }, { updatedAt: 123 })
    updateDetailFromSnapshot(client, summary, 'zh')
    expect(client.getQueryState(key)).toMatchObject({ dataUpdatedAt: 123, data: { status: 2 } })
    await client.invalidateQueries({ queryKey: key })
    updateDetailFromSnapshot(client, summary, 'zh')
    expect(client.getQueryState(key)?.isInvalidated).toBe(true)
    client.clear()
})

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
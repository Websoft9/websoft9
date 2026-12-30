import { expect, test } from '@playwright/test'

import type { AiSession } from '../../src/features/ai/ai-api'
import {
    formatRelativeSessionTime,
    groupSessionsByTime,
    sessionActivityTimestamp,
} from '../../src/features/ai/ai-session-history'

function session(id: string, updatedAt: string, pinned = false): AiSession {
    return {
        id,
        agent_id: 'websoft9',
        permission_mode: 'ask',
        scope: 'global',
        endpoint_id: null,
        app_id: null,
        title: id,
        pinned,
        created_at: updatedAt,
        updated_at: updatedAt,
    }
}

test.describe('AI session history grouping', () => {
    const now = new Date(2026, 11, 30, 12, 0, 0).getTime()
    const iso = (offsetMs: number) => new Date(now - offsetMs).toISOString()

    test('groups sessions into today, yesterday, previous 7 days, previous 30 days and older', () => {
        const grouped = groupSessionsByTime(
            [
                session('today', iso(30 * 60_000)),
                session('yesterday', iso(26 * 3_600_000)),
                session('week', iso(4 * 86_400_000)),
                session('month', iso(15 * 86_400_000)),
                session('older', iso(45 * 86_400_000)),
            ],
            now,
        )
        expect(grouped.map((group) => group.key)).toEqual(['today', 'yesterday', 'week', 'month', 'older'])
        expect(grouped.map((group) => group.sessions[0].id)).toEqual([
            'today',
            'yesterday',
            'week',
            'month',
            'older',
        ])
    })

    test('keeps pinned conversations in a separate first group', () => {
        const grouped = groupSessionsByTime(
            [session('today', iso(60_000)), session('pinned-old', iso(45 * 86_400_000), true)],
            now,
        )
        expect(grouped.map((group) => group.key)).toEqual(['pinned', 'today'])
        expect(grouped[0].sessions[0].id).toBe('pinned-old')
    })

    test('falls back to older for invalid timestamps', () => {
        const grouped = groupSessionsByTime([session('invalid', 'not-a-date')], now)
        expect(grouped).toEqual([
            {
                key: 'older',
                sessions: [expect.objectContaining({ id: 'invalid' })],
            },
        ])
        expect(sessionActivityTimestamp(session('invalid', 'not-a-date'))).toBeNull()
    })
})

test.describe('AI session relative time', () => {
    const now = new Date('2026-12-30T12:00:00.000Z').getTime()

    test('shows just now for very recent activity', () => {
        const item = session('recent', new Date(now - 20_000).toISOString())
        expect(formatRelativeSessionTime(item, 'en', 'Just now', now)).toBe('Just now')
    })

    test('formats minutes, hours and days relatively', () => {
        const minutes = session('minutes', new Date(now - 24 * 60_000).toISOString())
        const hours = session('hours', new Date(now - 4 * 3_600_000).toISOString())
        const days = session('days', new Date(now - 4 * 86_400_000).toISOString())
        expect(formatRelativeSessionTime(minutes, 'en', 'Just now', now)).toContain('24')
        expect(formatRelativeSessionTime(hours, 'en', 'Just now', now)).toContain('4')
        expect(formatRelativeSessionTime(days, 'en', 'Just now', now)).toContain('4')
    })
})

import type { AiSession } from './ai-api'

const MINUTE_MS = 60_000
const HOUR_MS = 3_600_000
const DAY_MS = 86_400_000

export type AiSessionHistoryGroupKey =
    | 'pinned'
    | 'today'
    | 'yesterday'
    | 'week'
    | 'month'
    | 'older'

export type AiSessionHistoryGroup = {
    key: AiSessionHistoryGroupKey
    sessions: AiSession[]
}

const GROUP_ORDER: AiSessionHistoryGroupKey[] = [
    'pinned',
    'today',
    'yesterday',
    'week',
    'month',
    'older',
]

export function sessionActivityTimestamp(session: AiSession): number | null {
    const raw = session.updated_at || session.created_at
    if (!raw) {
        return null
    }
    const parsed = Date.parse(raw)
    return Number.isFinite(parsed) ? parsed : null
}

export function sessionHistoryGroupLabelKey(key: AiSessionHistoryGroupKey): string {
    if (key === 'pinned') {
        return 'aiAssistant.pinnedLabel'
    }
    return `aiAssistant.historyGroups.${key}`
}

export function formatRelativeSessionTime(
    session: AiSession,
    language: string,
    justNowLabel: string,
    now = Date.now(),
): string {
    const timestamp = sessionActivityTimestamp(session)
    if (timestamp === null) {
        return ''
    }
    const delta = now - timestamp
    if (delta < MINUTE_MS) {
        return justNowLabel
    }
    const candidates: Array<[Intl.RelativeTimeFormatUnit, number]> = [
        ['minute', MINUTE_MS],
        ['hour', HOUR_MS],
        ['day', DAY_MS],
        ['month', 30 * DAY_MS],
        ['year', 365 * DAY_MS],
    ]
    let selected = candidates[0]
    for (const candidate of candidates) {
        if (delta >= candidate[1]) {
            selected = candidate
        }
    }
    const amount = Math.max(1, Math.round(delta / selected[1]))
    try {
        return new Intl.RelativeTimeFormat(language || 'en', {
            numeric: 'auto',
            style: 'narrow',
        }).format(-amount, selected[0])
    } catch {
        return ''
    }
}

export function formatSessionAbsoluteTime(session: AiSession, language: string): string {
    const timestamp = sessionActivityTimestamp(session)
    if (timestamp === null) {
        return ''
    }
    try {
        return new Date(timestamp).toLocaleString(language || undefined)
    } catch {
        return new Date(timestamp).toISOString()
    }
}

export function groupSessionsByTime(sessions: AiSession[], now = Date.now()): AiSessionHistoryGroup[] {
    const startOfToday = new Date(now)
    startOfToday.setHours(0, 0, 0, 0)
    const todayStart = startOfToday.getTime()
    const buckets: Record<AiSessionHistoryGroupKey, AiSession[]> = {
        pinned: [],
        today: [],
        yesterday: [],
        week: [],
        month: [],
        older: [],
    }
    for (const session of sessions) {
        if (session.pinned) {
            buckets.pinned.push(session)
            continue
        }
        const timestamp = sessionActivityTimestamp(session)
        if (timestamp === null) {
            buckets.older.push(session)
        } else if (timestamp >= todayStart) {
            buckets.today.push(session)
        } else if (timestamp >= todayStart - DAY_MS) {
            buckets.yesterday.push(session)
        } else if (timestamp >= todayStart - 7 * DAY_MS) {
            buckets.week.push(session)
        } else if (timestamp >= todayStart - 30 * DAY_MS) {
            buckets.month.push(session)
        } else {
            buckets.older.push(session)
        }
    }
    return GROUP_ORDER.filter((key) => buckets[key].length > 0).map((key) => ({
        key,
        sessions: buckets[key],
    }))
}

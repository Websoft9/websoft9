export type DomainCheckStatus =
    | 'ok'
    | 'not_found'
    | 'wrong_target'
    | 'proxied'
    | 'conflict'
    | 'skipped'

export type DomainCheckItem = {
    domain: string
    status: DomainCheckStatus
    message?: string | null
}

export type DomainCheckResult = Record<string, DomainCheckItem>

type ResponsePayload = {
    expected?: { host?: string | null; ips?: string[] }
    results?: Array<{ domain: string; status: string; message?: string | null }>
}

/**
 * Asks the backend whether these hostnames already point at this platform.
 *
 * The answer is advisory: an environment without outbound DNS reports every domain as
 * `skipped`, so callers must never block on anything except `conflict`.
 */
export async function checkDomains(
    domains: string[],
    expectedHost: string,
    options: { fresh?: boolean; excludeApp?: string; excludeProxyId?: number | null; availabilityOnly?: boolean } = {},
): Promise<DomainCheckResult> {
    const targets = domains.map((domain) => domain.trim()).filter(Boolean)
    if (targets.length === 0) return {}

    const response = await fetch('/api/domains/check', {
        method: 'POST',
        credentials: 'include',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({
            domains: targets,
            expected_host: expectedHost || null,
            fresh: Boolean(options.fresh),
            exclude_app: options.excludeApp ?? null,
            exclude_proxy_id: options.excludeProxyId ?? null,
            availability_only: Boolean(options.availabilityOnly),
        }),
    })
    if (!response.ok) {
        throw new Error(`Domain check failed: ${response.status}`)
    }

    const payload = (await response.json()) as ResponsePayload
    const result: DomainCheckResult = {}
    for (const item of payload.results ?? []) {
        result[item.domain.toLowerCase()] = {
            domain: item.domain,
            status: (item.status as DomainCheckStatus) ?? 'skipped',
            message: item.message ?? null,
        }
    }
    return result
}

export function domainRecommendationBase(name: string, group: { id: string; usage: string } | undefined,
    groups: { id: string; usage: string }[]) {
    const usage = group && groups.length > 1
        ? (groups.filter(item => item.usage === group.usage).length > 1 ? group.id : group.usage) : ''
    return [name, usage].filter(Boolean).join('-').toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-+|-+$/g, '')
}

export function domainRecommendationCandidates(base: string, suffix: string, occupied: Set<string>) {
    return Array.from({ length: 10 }, (_, index) => {
        const sequence = index > 0 ? `-${index}` : ''
        return `${base.slice(0, 63 - sequence.length).replace(/-+$/, '')}${sequence}${suffix}`
    }).filter(host => !occupied.has(host.toLowerCase()))
}

export async function firstAvailableDomain(candidates: string[]) {
    if (!candidates.length) return null
    const results = await checkDomains(candidates, '', { availabilityOnly: true })
    return candidates.find(host => results[host.toLowerCase()] && results[host.toLowerCase()].status !== 'conflict') ?? null
}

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
    options: { fresh?: boolean; excludeApp?: string } = {},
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

export type PortSuggestion = {
    key: string
    port: number | null
}

export type PortProtocol = 'tcp' | 'udp'

export type PortCheckResult = {
    port: number
    available: boolean
    reason: string | null
}

export type PortCheckStatus = 'checking' | 'available' | 'occupied' | 'failed' | 'invalid'

export type PortSettingKeyOptions = {
    /** An external database profile treats W9_DB_PORT_SET as the remote database port. */
    externalDatabase?: boolean
}

export function isPortSettingKey(key: string, options: PortSettingKeyOptions = {}) {
    const normalizedKey = key.toUpperCase()
    if (!normalizedKey.includes('PORT_SET')) {
        return false
    }
    return !(Boolean(options.externalDatabase) && normalizedKey === 'W9_DB_PORT_SET')
}

export async function fetchPortSuggestions(
    keys: string[],
    options: { exclude?: number[]; signal?: AbortSignal; protocols?: PortProtocol[] } = {},
): Promise<PortSuggestion[]> {
    const response = await fetch('/api/ports/suggest', {
        method: 'POST',
        credentials: 'include',
        headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            ports: keys.map((key) => ({ key, protocols: options.protocols })),
            // Ports already shown in the dialog must not come back as suggestions.
            exclude: options.exclude ?? [],
        }),
        signal: options.signal,
    })

    if (!response.ok) {
        throw new Error(`Failed to suggest free ports: ${response.status}`)
    }

    const payload = (await response.json()) as { suggestions?: PortSuggestion[] }
    return payload.suggestions ?? []
}

export async function checkPortAvailability(port: number, protocol?: PortProtocol): Promise<PortCheckResult> {
    const response = await fetch(`/api/ports/check?ports=${port}${protocol ? `&protocol=${protocol}` : ''}`, {
        credentials: 'include',
        headers: {
            Accept: 'application/json',
        },
    })

    if (!response.ok) {
        throw new Error(`Failed to check port ${port}: ${response.status}`)
    }

    const payload = (await response.json()) as { results?: PortCheckResult[] }
    const result = payload.results?.find((item) => item.port === port)
    if (!result) {
        throw new Error(`Missing port check result for ${port}`)
    }
    return result
}

export type RecommendablePortGroup = {
    id: string
    service: string
    container_port: number | null
    protocol: string
}

export type PortRecommendationState = {
    isOpen: (groupId: string) => boolean
    getPort: (groupId: string) => string | null
}

export type PortRecommendationOptions = {
    targetId: string
    groups: readonly RecommendablePortGroup[]
    state: PortRecommendationState
    /** Stop allocating when the caller has already closed or filled this group. */
    isCancelled?: () => boolean
    /** Optional dependency hooks used by tests. */
    suggest?: typeof fetchPortSuggestions
    check?: typeof checkPortAvailability
}

const normalizeProtocol = (protocol: string): PortProtocol => protocol === 'udp' ? 'udp' : 'tcp'
const parsePort = (value: string | null): number | null => {
    const trimmed = (value ?? '').trim()
    if (!/^\d{1,5}$/.test(trimmed)) return null
    const port = Number(trimmed)
    return port >= 1 && port <= 65535 ? port : null
}

/**
 * Pick a free host port for one access group. Installation and the My Apps
 * access panel both use this function so same-port TCP/UDP listeners share one
 * host port whenever possible.
 */
export async function recommendPortForGroup({
    targetId,
    groups,
    state,
    isCancelled = () => false,
    suggest = fetchPortSuggestions,
    check = checkPortAvailability,
}: PortRecommendationOptions): Promise<number | null> {
    const target = groups.find((group) => group.id === targetId)
    if (!target) return null
    const protocol = normalizeProtocol(target.protocol)
    const sibling = groups.find((group) => group.id !== targetId
        && group.service === target.service
        && group.container_port === target.container_port
        && normalizeProtocol(group.protocol) !== protocol)
    const usedPorts = (forProtocol: PortProtocol, excludeId = targetId) => new Set(groups.flatMap((group) => {
        if (group.id === excludeId || normalizeProtocol(group.protocol) !== forProtocol || !state.isOpen(group.id)) {
            return []
        }
        const port = parsePort(state.getPort(group.id))
        return port === null ? [] : [port]
    }))
    const isUsable = async (port: number, allowUnchecked = true) => {
        if (usedPorts(protocol).has(port)) return false
        try {
            return (await check(port, protocol)).available
        } catch {
            // An unreachable check must not block the suggestion.
            return allowUnchecked
        }
    }
    const rejected = new Set<number>()

    if (sibling) {
        const siblingPort = state.isOpen(sibling.id) ? parsePort(state.getPort(sibling.id)) : null
        if (siblingPort !== null) {
            if (await isUsable(siblingPort, false)) return siblingPort
            rejected.add(siblingPort)
        } else {
            const siblingProtocol = normalizeProtocol(sibling.protocol)
            const exclude = [...new Set([
                ...usedPorts(protocol),
                ...usedPorts(siblingProtocol),
            ])]
            const suggestions = await suggest([targetId], {
                exclude,
                protocols: [protocol, siblingProtocol],
            }).catch(() => [])
            if (isCancelled()) return null
            const candidate = suggestions.find((item) => item.key === targetId)?.port ?? null
            if (candidate !== null && await isUsable(candidate, false)) return candidate
            if (candidate !== null) rejected.add(candidate)
        }
    }

    for (let attempt = 0; attempt < 4; attempt += 1) {
        if (isCancelled()) return null
        const exclude = [...new Set([...usedPorts(protocol), ...rejected])]
        let candidate: number | null = null
        try {
            const suggestions = await suggest([targetId], { exclude, protocols: [protocol] })
            candidate = suggestions.find((item) => item.key === targetId)?.port ?? null
        } catch {
            return null
        }
        if (isCancelled()) return null
        if (candidate === null) break
        rejected.add(candidate)
        if (!(await isUsable(candidate))) continue
        return candidate
    }

    if (isCancelled()) return null
    const containerPort = target.container_port ?? 0
    if (containerPort > 0 && !rejected.has(containerPort) && await isUsable(containerPort)) {
        return containerPort
    }
    return null
}

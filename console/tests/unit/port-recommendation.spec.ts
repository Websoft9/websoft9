import { expect, test } from '@playwright/test'

import {
    recommendPortForGroup,
    type PortRecommendationState,
    type RecommendablePortGroup,
} from '../../src/features/app-store/app-store-ports'

const group = (id: string, protocol: 'tcp' | 'udp', containerPort = 5140): RecommendablePortGroup => ({
    id,
    service: 'graylog',
    container_port: containerPort,
    protocol,
})

const stateFrom = (ports: Record<string, string | null>): PortRecommendationState => ({
    isOpen: (groupId) => (ports[groupId] ?? null) !== null,
    getPort: (groupId) => ports[groupId] ?? null,
})

const available = async (port: number) => ({ port, available: true, reason: null })

test('reuses the open sibling port for TCP and UDP on the same container port', async () => {
    let suggestionCalls = 0
    const port = await recommendPortForGroup({
        targetId: '5140/udp',
        groups: [group('5140/tcp', 'tcp'), group('5140/udp', 'udp')],
        state: stateFrom({ '5140/tcp': '9006' }),
        suggest: async () => {
            suggestionCalls += 1
            return []
        },
        check: available,
    })

    expect(port).toBe(9006)
    expect(suggestionCalls).toBe(0)
})

test('asks for one port shared by both protocols when the sibling is not open yet', async () => {
    let requestedProtocols: string[] | undefined
    const port = await recommendPortForGroup({
        targetId: '5140/tcp',
        groups: [group('5140/tcp', 'tcp'), group('5140/udp', 'udp')],
        state: stateFrom({}),
        suggest: async (keys, options) => {
            requestedProtocols = options?.protocols
            return keys.map((key) => ({ key, port: 9006 }))
        },
        check: available,
    })

    expect(port).toBe(9006)
    expect(requestedProtocols).toEqual(['tcp', 'udp'])
})

test('moves to another port when the sibling port is occupied for this protocol', async () => {
    const excluded: number[][] = []
    const port = await recommendPortForGroup({
        targetId: '5140/udp',
        groups: [group('5140/tcp', 'tcp'), group('5140/udp', 'udp')],
        state: stateFrom({ '5140/tcp': '9006' }),
        suggest: async (keys, options) => {
            excluded.push(options?.exclude ?? [])
            return keys.map((key) => ({ key, port: 9007 }))
        },
        check: async (port) => ({ port, available: port !== 9006, reason: null }),
    })

    expect(port).toBe(9007)
    expect(excluded[0]).toContain(9006)
})

test('falls back to the container port when the platform range is exhausted', async () => {
    const port = await recommendPortForGroup({
        targetId: '5140/tcp',
        groups: [group('5140/tcp', 'tcp'), group('5140/udp', 'udp')],
        state: stateFrom({}),
        suggest: async (keys) => keys.map((key) => ({ key, port: null })),
        check: available,
    })

    expect(port).toBe(5140)
})

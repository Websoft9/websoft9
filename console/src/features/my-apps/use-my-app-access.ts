import { useQuery } from '@tanstack/react-query'

export type MyAppAccessProfile = {
    enabled: boolean
    source: 'builtin' | 'profile' | 'unknown'
    locked: boolean
    forward_host?: string | null
    forward_port?: number | null
    forward_scheme: 'http' | 'https'
    default_scheme?: 'http' | 'https'
    require_https?: boolean
}

export type MyAppAccessCandidate = {
    container_name: string
    forward_host: string
    forward_port: number
    published_ports: string[]
}

export type MyAppProxyHost = {
    proxy_id: number
    domain_names: string[]
    enabled?: boolean
    certificate_id?: number | null
    certificate_name?: string | null
    ssl_forced?: boolean
}

export type MyAppCertificate = {
    id: number
    nice_name?: string | null
    domain_names?: string[]
    provider?: string | null
}

export type MyAppCredentialDescriptor = {
    field: string
    source: 'container-file' | 'container-log' | 'instance-config'
    kind?: 'initial' | 'login'
    note?: string | null
    roles?: string[]
}

export type MyAppCredentialResult = MyAppCredentialDescriptor & {
    status: 'ready' | 'unavailable' | 'error'
    content?: string | null
    error_code?: string | null
}

export type MyAppCliCommand = {
    id: string
    command: string
    field?: 'password' | 'token'
    action?: 'read' | 'generate' | 'set'
}

export type MyAppCliCommandResult = {
    command: string
    status: 'ready' | 'error'
    output?: string | null
    error_code?: string | null
}

export type MyAppAccessOverview = {
    app_id: string
    app_dist?: string | null
    requires_definition: boolean
    profile: MyAppAccessProfile
    candidates: MyAppAccessCandidate[]
    proxy_hosts: MyAppProxyHost[]
    certificates: MyAppCertificate[]
    credentials?: MyAppCredentialDescriptor[]
    cli_commands?: MyAppCliCommand[]
    credential_login_help?: string | null
    service_entries?: Array<{ role: string; url: string }>
    service_purposes?: Record<string, string>
    service_groups?: Array<{
        service: string
        forward_host?: string | null
        container_port: number | null
        protocol: string
        usage?: string | null
        domain_scheme?: 'http' | 'https' | null
        domain_updates_environment?: boolean
        can_set_primary_domain?: boolean
        mapped_port?: number | null
        configured_port?: number | null
        external_address?: string | null
        internal_address?: string | null
        database_like?: boolean
        schemes?: string[]
        roles: string[]
        entries: Array<{ role: string; url: string; direct_url?: string | null }>
        bindings: MyAppProxyHost[]
        primary_domain?: string | null
    }>
}

type MyAppAccessError = Error & {
    statusCode?: number
}

async function fetchJson<T>(url: string, errorMessage: string) {
    const response = await fetch(url, {
        credentials: 'include',
        headers: {
            Accept: 'application/json',
        },
    })

    if (!response.ok) {
        const error = new Error(`${errorMessage}: ${response.status}`) as MyAppAccessError
        error.statusCode = response.status
        throw error
    }

    return (await response.json()) as T
}

export async function readMyAppCredential(appId: string, field: string, signal: AbortSignal): Promise<MyAppCredentialResult> {
    const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/credentials/${encodeURIComponent(field)}`, {
        method: 'POST',
        credentials: 'include',
        cache: 'no-store',
        signal,
        headers: { Accept: 'application/json' },
    })
    if (!response.ok) {
        const error = new Error('Credential request failed') as MyAppAccessError
        error.statusCode = response.status
        throw error
    }
    return response.json() as Promise<MyAppCredentialResult>
}

export async function executeMyAppCliCommand(appId: string, command: string, signal: AbortSignal): Promise<MyAppCliCommandResult> {
    const response = await fetch(`/api/apps/${encodeURIComponent(appId)}/access/cli`, {
        method: 'POST',
        credentials: 'include',
        cache: 'no-store',
        signal,
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({ command }),
    })
    if (!response.ok) {
        const error = new Error('CLI command request failed') as MyAppAccessError
        error.statusCode = response.status
        throw error
    }
    return response.json() as Promise<MyAppCliCommandResult>
}

export function useMyAppAccess(appId: string | undefined) {
    return useQuery<MyAppAccessOverview, MyAppAccessError>({
        queryKey: ['my-app-access', appId],
        enabled: Boolean(appId),
        queryFn: async () => {
            return fetchJson<MyAppAccessOverview>(`/api/apps/${encodeURIComponent(appId ?? '')}/access`, 'Failed to load app access')
        },
        staleTime: 5_000,
    })
}
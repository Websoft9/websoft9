export type AiScope = 'global' | 'appstore' | 'myapps'

export type AiModel = {
    provider_id: string
    id: string
    name: string
    enabled: boolean
}

export type AiModelRef = {
    provider_id: string
    id: string
}

export type AiModelsResponse = {
    models: AiModel[]
    default_model: AiModelRef | null
}

export type AiStatus = {
    available: boolean
    ready: boolean
}

export type AiCustomProvider = {
    provider_id: string
    name: string
    base_url: string
    model_id: string | null
    model_name: string
    api_key_configured: boolean
}

export type AiFormOption = {
    value: string
    label: string
    description?: string
}

export type AiFormWhen = {
    key: string
    op: 'eq' | 'neq'
    value: string | number | boolean
}

export type AiFormField = {
    key: string
    type: 'string' | 'number' | 'integer' | 'boolean' | 'multiselect' | 'external'
    title?: string
    description?: string
    required?: boolean
    hidden?: boolean
    when?: AiFormWhen[]
    default?: string | number | boolean | string[]
    options?: AiFormOption[]
    placeholder?: string
    format?: string
    minLength?: number
    maxLength?: number
    pattern?: string
    custom?: boolean
    url?: string
}

export type AiIntegrationMethod =
    | { type: 'key'; label?: string; form?: AiFormField[] }
    | { type: 'oauth'; id: string; label: string; form?: AiFormField[] }
    | { type: 'external'; id: string; label: string; form?: AiFormField[] }
    | { type: 'command'; id: string; label: string; command?: string[] }
    | { type: 'env'; names?: string[] }

export type AiIntegrationConnection = {
    type?: 'credential' | 'env'
    id?: string
    label?: string
    method?: 'key' | 'oauth' | 'external'
    active?: boolean
    name?: string
    status?: { status?: string; message?: string; url?: string }
    experimental?: Record<string, unknown>
}

export type AiIntegration = {
    id: string
    name: string
    methods: AiIntegrationMethod[]
    connections: AiIntegrationConnection[]
}

export type AiOAuthAttempt = {
    attemptID: string
    url?: string
    instructions?: string
    mode?: 'auto' | 'code'
    paste?: boolean
    notice?: string
    time?: { created?: number; expires?: number }
}

export type AiAttemptStatus = {
    status: 'pending' | 'complete' | 'failed' | 'expired'
    message?: string
    time?: { created?: number; expires?: number }
}

export type AiSession = {
    id: string
    scope: AiScope
    endpoint_id: number | null
    app_id: string | null
    title: string
    pinned: boolean
    created_at: string
    updated_at: string
}

export type AiMessageAttachment = {
    name: string
    mime?: string
    previewUrl?: string
}

export type AiUploadAttachment = {
    id: string
    name: string
    mime: string
    size: number
    uri: string
}

export type AiMessage = {
    role: 'user' | 'assistant'
    text: string
    error_code?: string
    streaming?: boolean
    attachments?: AiMessageAttachment[]
}

export type AiChatPayload = {
    session_id?: string
    scope: AiScope
    app_id?: string
    endpoint_id?: number
    message: string
    query?: string
    locale?: string
    provider_id?: string
    model_id?: string
    files?: { uri: string; name?: string }[]
}

export type AiSessionListParams = {
    scope?: AiScope
    appId?: string
    endpointId?: number
    limit?: number
}

type ErrorPayload = {
    code?: string
    details?: string
    message?: string
}

export const AI_ERROR_CODES = new Set([
    'AI_DISABLED',
    'AI_UNAVAILABLE',
    'AI_MODEL_MISSING',
    'AI_MODEL_INVALID',
    'AI_INVALID_PROVIDER',
    'AI_NO_MODELS',
    'AI_INVALID_SCOPE',
    'AI_INVALID_APP',
    'AI_INVALID_REQUEST',
    'AI_ATTACHMENT_INVALID',
    'AI_ATTACHMENT_TOO_LARGE',
    'AI_SESSION_SCOPE_MISMATCH',
    'AI_NOT_FOUND',
    'AI_AUTH_REQUIRED',
    'AI_PROVIDER_LIMIT',
    'AI_PROVIDER_AUTH',
    'AI_TIMEOUT',
    'AI_ABORTED',
    'AI_ERROR',
])

export class AiApiError extends Error {
    readonly status: number
    readonly code?: string

    constructor(status: number, code?: string, message?: string) {
        super(message ?? `AI API request failed with HTTP ${status}`)
        this.name = 'AiApiError'
        this.status = status
        this.code = code
    }
}

function errorCodeFromPayload(payload: ErrorPayload | null): string | undefined {
    if (!payload) {
        return undefined
    }
    if (payload.code) {
        return payload.code
    }
    if (payload.details && /^[A-Z][A-Z0-9_]+$/.test(payload.details)) {
        return payload.details
    }
    return undefined
}

async function createAiApiError(response: Response): Promise<AiApiError> {
    let payload: ErrorPayload | null = null
    try {
        payload = (await response.json()) as ErrorPayload
    } catch {
        payload = null
    }
    return new AiApiError(response.status, errorCodeFromPayload(payload), payload?.message)
}

async function requestJson<T>(input: string, init?: RequestInit): Promise<T> {
    const headers = new Headers(init?.headers)
    headers.set('Accept', 'application/json')
    if (init?.body) {
        headers.set('Content-Type', 'application/json')
    }
    const response = await fetch(input, {
        ...init,
        credentials: 'include',
        headers,
    })
    if (!response.ok) {
        throw await createAiApiError(response)
    }
    return (await response.json()) as T
}

export function aiErrorMessageKey(code?: string) {
    if (code && AI_ERROR_CODES.has(code)) {
        return `aiAssistant.errors.${code}`
    }
    return 'aiAssistant.errors.generic'
}

export function fetchAiStatus() {
    return requestJson<AiStatus>('/api/ai/status')
}

export function fetchAiModels() {
    return requestJson<AiModelsResponse>('/api/ai/models')
}

export function updateAiModelVisibility(payload: {
    provider_id: string
    model_id?: string
    enabled: boolean
}) {
    return requestJson<AiModelsResponse>('/api/ai/models/visibility', {
        method: 'PATCH',
        body: JSON.stringify(payload),
    })
}

export async function fetchAiCustomProvider() {
    const payload = await requestJson<{ provider: AiCustomProvider | null }>('/api/ai/provider')
    return payload.provider
}

export function updateAiCustomProvider(payload: {
    base_url: string
    model_id: string
    model_name?: string
    api_key?: string
}) {
    return requestJson<{ provider: AiCustomProvider | null; models: AiModel[] }>('/api/ai/provider', {
        method: 'PUT',
        body: JSON.stringify(payload),
    })
}

export async function fetchAiIntegrations() {
    const payload = await requestJson<{ integrations: AiIntegration[] }>('/api/ai/integrations')
    return payload.integrations
}

export function deleteAiIntegration(integrationId: string) {
    return requestJson<{ ok: boolean }>(`/api/ai/integrations/${encodeURIComponent(integrationId)}`, {
        method: 'DELETE',
    })
}

export function connectAiIntegrationKey(
    integrationId: string,
    payload: { key: string; answer?: Record<string, unknown>; label?: string },
) {
    return requestJson<{ ok: boolean }>(`/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/key`, {
        method: 'POST',
        body: JSON.stringify(payload),
    })
}

export function connectAiIntegrationOAuth(
    integrationId: string,
    payload: { method_id: string; answer?: Record<string, unknown>; label?: string },
) {
    return requestJson<AiOAuthAttempt>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/oauth`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
        },
    )
}

export function fetchAiIntegrationOAuthAttempt(integrationId: string, attemptId: string) {
    return requestJson<AiAttemptStatus>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/oauth/${encodeURIComponent(attemptId)}`,
    )
}

export function completeAiIntegrationOAuth(integrationId: string, attemptId: string, code?: string) {
    return requestJson<{ ok: boolean }>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/oauth/${encodeURIComponent(attemptId)}/complete`,
        {
            method: 'POST',
            body: JSON.stringify({ code: code?.trim() || null }),
        },
    )
}

export function cancelAiIntegrationOAuth(integrationId: string, attemptId: string) {
    return requestJson<{ ok: boolean }>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/oauth/${encodeURIComponent(attemptId)}`,
        { method: 'DELETE' },
    )
}

export function connectAiIntegrationExternal(
    integrationId: string,
    payload: { method_id: string; answer?: Record<string, unknown>; label?: string },
) {
    return requestJson<{ ok: boolean }>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/external`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
        },
    )
}

export function connectAiIntegrationCommand(
    integrationId: string,
    payload: { method_id: string; label?: string },
) {
    return requestJson<AiOAuthAttempt>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/command`,
        {
            method: 'POST',
            body: JSON.stringify(payload),
        },
    )
}

export function fetchAiIntegrationCommandAttempt(integrationId: string, attemptId: string) {
    return requestJson<AiAttemptStatus>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/command/${encodeURIComponent(attemptId)}`,
    )
}

export function cancelAiIntegrationCommand(integrationId: string, attemptId: string) {
    return requestJson<{ ok: boolean }>(
        `/api/ai/integrations/${encodeURIComponent(integrationId)}/connect/command/${encodeURIComponent(attemptId)}`,
        { method: 'DELETE' },
    )
}

export function deleteAiCredential(credentialId: string) {
    return requestJson<{ ok: boolean }>(`/api/ai/credentials/${encodeURIComponent(credentialId)}`, {
        method: 'DELETE',
    })
}

export function activateAiCredential(credentialId: string) {
    return requestJson<{ ok: boolean }>(`/api/ai/credentials/${encodeURIComponent(credentialId)}/activate`, {
        method: 'POST',
    })
}

export async function fetchAiSessions(params: AiSessionListParams = {}) {
    const search = new URLSearchParams()
    if (params.scope) {
        search.set('scope', params.scope)
    }
    if (params.appId) {
        search.set('app_id', params.appId)
    }
    if (params.endpointId !== undefined) {
        search.set('endpoint_id', String(params.endpointId))
    }
    if (params.limit !== undefined) {
        search.set('limit', String(params.limit))
    }
    const query = search.toString()
    const payload = await requestJson<{ sessions: AiSession[] }>(
        `/api/ai/sessions${query ? `?${query}` : ''}`,
    )
    return payload.sessions
}

export async function fetchAiMessages(sessionId: string) {
    const payload = await requestJson<{ messages: AiMessage[] }>(
        `/api/ai/sessions/${encodeURIComponent(sessionId)}/messages`,
    )
    return payload.messages
}

export function abortAiChat(sessionId: string) {
    return requestJson<{ ok: boolean }>('/api/ai/abort', {
        method: 'POST',
        body: JSON.stringify({ session_id: sessionId }),
    })
}

export function updateAiSession(
    sessionId: string,
    payload: { title?: string; pinned?: boolean },
) {
    return requestJson<AiSession>(`/api/ai/sessions/${encodeURIComponent(sessionId)}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
    })
}

export function deleteAiSession(sessionId: string) {
    return requestJson<{ ok: boolean }>(`/api/ai/sessions/${encodeURIComponent(sessionId)}`, {
        method: 'DELETE',
    })
}

function consumeSseBlock(
    block: string,
    onEvent: (event: string, data: Record<string, unknown>) => void,
) {
    let eventName = 'message'
    const dataLines: string[] = []
    for (const rawLine of block.split('\n')) {
        const line = rawLine.replace(/\r$/, '')
        if (line.startsWith('event:')) {
            eventName = line.slice(6).trim()
        } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart())
        }
    }
    if (dataLines.length === 0) {
        return
    }
    try {
        const parsed = JSON.parse(dataLines.join('\n')) as unknown
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
            onEvent(eventName, parsed as Record<string, unknown>)
        }
    } catch {
        // Ignore a malformed frame and keep reading.
    }
}

export type AiRegeneratePayload = {
    query?: string
    locale?: string
    provider_id?: string
    model_id?: string
}

async function streamAiRequest(
    input: string,
    payload: AiChatPayload | AiRegeneratePayload,
    onEvent: (event: string, data: Record<string, unknown>) => void,
    signal?: AbortSignal,
) {
    const response = await fetch(input, {
        method: 'POST',
        credentials: 'include',
        headers: {
            Accept: 'text/event-stream',
            'Content-Type': 'application/json',
        },
        body: JSON.stringify(payload),
        signal,
    })
    if (!response.ok) {
        throw await createAiApiError(response)
    }
    const sessionId = response.headers.get('X-AI-Session-ID')
    if (!response.body) {
        throw new AiApiError(response.status, 'AI_UNAVAILABLE')
    }

    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    try {
        while (true) {
            const { value, done } = await reader.read()
            if (done) {
                break
            }
            buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n')
            let separator = buffer.indexOf('\n\n')
            while (separator >= 0) {
                const block = buffer.slice(0, separator)
                buffer = buffer.slice(separator + 2)
                consumeSseBlock(block, onEvent)
                separator = buffer.indexOf('\n\n')
            }
        }
        buffer += decoder.decode()
        if (buffer.trim()) {
            consumeSseBlock(buffer, onEvent)
        }
    } finally {
        reader.releaseLock()
    }
    return sessionId
}

export function streamAiChat(
    payload: AiChatPayload,
    onEvent: (event: string, data: Record<string, unknown>) => void,
    signal?: AbortSignal,
) {
    return streamAiRequest('/api/ai/chat', payload, onEvent, signal)
}

export function regenerateAiChat(
    sessionId: string,
    payload: AiRegeneratePayload,
    onEvent: (event: string, data: Record<string, unknown>) => void,
    signal?: AbortSignal,
) {
    return streamAiRequest(
        `/api/ai/sessions/${encodeURIComponent(sessionId)}/regenerate`,
        payload,
        onEvent,
        signal,
    )
}

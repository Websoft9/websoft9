import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { resolveAppCatalogLocale } from '../../shared/i18n/i18n'
import {
    AiApiError,
    ASK_AI_AGENT_ID,
    abortAiChat,
    deleteAiSession,
    fetchAiMessages,
    fetchAiSessionPermissions,
    fetchAiSessions,
    regenerateAiChat,
    replyAiPermission,
    streamAiChat,
    updateAiSession,
    type AiMessage,
    type AiModelRef,
    type AiPermissionDecision,
    type AiPermissionMode,
    type AiPermissionRequest,
    type AiSession,
    type AiUploadAttachment,
} from './ai-api'
import type { AiPageContext } from './ai-page-context'

function mergeAttachmentPreviews(history: AiMessage[], previous: AiMessage[]): AiMessage[] {
    const previews = new Map<string, string>()
    previous.forEach((message) => {
        message.attachments?.forEach((attachment) => {
            if (attachment.previewUrl) {
                previews.set(attachment.name, attachment.previewUrl)
            }
        })
    })
    if (previews.size === 0) {
        return history
    }
    return history.map((message) =>
        message.attachments?.length
            ? {
                ...message,
                attachments: message.attachments.map((attachment) => ({
                    ...attachment,
                    previewUrl: attachment.previewUrl ?? previews.get(attachment.name),
                })),
            }
            : message,
    )
}

type ChatEntry = {
    messages: AiMessage[]
    permissions: AiPermissionRequest[]
    permissionMode: AiPermissionMode
    isStreaming: boolean
}

type StreamHandle = {
    controller: AbortController
    stopped: boolean
}

const EMPTY_MESSAGES: AiMessage[] = []
const EMPTY_PERMISSIONS: AiPermissionRequest[] = []
const EMPTY_ENTRY: ChatEntry = {
    messages: EMPTY_MESSAGES,
    permissions: EMPTY_PERMISSIONS,
    permissionMode: 'ask',
    isStreaming: false,
}
const DRAFT_PREFIX = 'draft:'

function upsertPermission(
    permissions: AiPermissionRequest[],
    permission: AiPermissionRequest,
): AiPermissionRequest[] {
    const index = permissions.findIndex((item) => item.id === permission.id)
    if (index < 0) {
        return [...permissions, permission]
    }
    const next = [...permissions]
    next[index] = permission
    return next
}

function removePermission(permissions: AiPermissionRequest[], requestId: string): AiPermissionRequest[] {
    return permissions.filter((item) => item.id !== requestId)
}

function isDraftKey(key: string) {
    return key.startsWith(DRAFT_PREFIX)
}

function appendAssistantText(messages: AiMessage[], text: string): AiMessage[] {
    if (messages.length === 0) {
        return messages
    }
    const next = [...messages]
    const last = next[next.length - 1]
    if (!last || last.role !== 'assistant') {
        return messages
    }
    next[next.length - 1] = { ...last, text: last.text + text }
    return next
}

function markAssistantError(messages: AiMessage[], code: string): AiMessage[] {
    if (messages.length === 0) {
        return messages
    }
    const next = [...messages]
    const last = next[next.length - 1]
    if (!last || last.role !== 'assistant') {
        return messages
    }
    next[next.length - 1] = { ...last, error_code: code }
    return next
}

function finishAssistantStreaming(messages: AiMessage[]): AiMessage[] {
    if (messages.length === 0) {
        return messages
    }
    const next = [...messages]
    const last = next[next.length - 1]
    if (last && last.role === 'assistant' && last.streaming) {
        next[next.length - 1] = { ...last, streaming: false }
    }
    return next
}

function replaceAssistantForRegenerate(messages: AiMessage[]): AiMessage[] {
    const next = [...messages]
    let lastUserIndex = -1
    next.forEach((item, index) => {
        if (item.role === 'user') {
            lastUserIndex = index
        }
    })
    if (lastUserIndex >= 0) {
        return [...next.slice(0, lastUserIndex + 1), { role: 'assistant', text: '', streaming: true }]
    }
    return [...next, { role: 'assistant', text: '', streaming: true }]
}

type UseAiChatParams = {
    agentId?: string
    pageContext?: AiPageContext | null
    initialSessionId?: string
}

const AI_SESSION_STORAGE_PREFIX = 'websoft9:ai-session'

export function clearAiSessionStorage() {
    try {
        const keys: string[] = []
        for (let index = 0; index < window.localStorage.length; index += 1) {
            const key = window.localStorage.key(index)
            if (key?.startsWith(AI_SESSION_STORAGE_PREFIX)) {
                keys.push(key)
            }
        }
        for (const key of keys) {
            window.localStorage.removeItem(key)
        }
    } catch {
        // Storage may be unavailable in restricted browser contexts.
    }
}

export function useAiChat({ agentId = ASK_AI_AGENT_ID, pageContext, initialSessionId }: UseAiChatParams) {
    const { i18n } = useTranslation('shell')
    const draftCounterRef = useRef(0)
    const makeDraftKey = useCallback(
        () => `${DRAFT_PREFIX}${Date.now()}:${draftCounterRef.current++}`,
        [],
    )
    const initialSession = initialSessionId?.trim() ?? ''
    const [activeKey, setActiveKeyState] = useState<string>(() => initialSession || makeDraftKey())
    const activeKeyRef = useRef(activeKey)
    const [entries, setEntries] = useState<Record<string, ChatEntry>>({})
    const entriesRef = useRef<Record<string, ChatEntry>>({})
    const streamsRef = useRef<Map<string, StreamHandle>>(new Map())
    const loadRequestRef = useRef(0)
    const [loadingSession, setLoadingSession] = useState(false)
    const [errorCode, setErrorCode] = useState<string | null>(null)
    const [sessions, setSessions] = useState<AiSession[]>([])
    const [sessionsLoading, setSessionsLoading] = useState(false)

    const activateKey = useCallback((key: string) => {
        activeKeyRef.current = key
        setActiveKeyState(key)
    }, [])

    const mutateEntry = useCallback((key: string, updater: (entry: ChatEntry) => ChatEntry) => {
        const current = entriesRef.current[key] ?? EMPTY_ENTRY
        const nextEntry = updater(current)
        const nextEntries = { ...entriesRef.current, [key]: nextEntry }
        entriesRef.current = nextEntries
        setEntries(nextEntries)
    }, [])

    const setEntryStreaming = useCallback(
        (key: string, streaming: boolean) => {
            mutateEntry(key, (entry) => ({
                ...entry,
                isStreaming: streaming,
                messages: streaming ? entry.messages : finishAssistantStreaming(entry.messages),
            }))
        },
        [mutateEntry],
    )

    const loadSessions = useCallback(async () => {
        setSessionsLoading(true)
        try {
            const items = await fetchAiSessions({ agentId, limit: 20 })
            setSessions(items)
        } catch {
            // History is optional; keep the current conversation usable.
        } finally {
            setSessionsLoading(false)
        }
    }, [agentId])

    const migrateStreamToSession = useCallback(
        (oldKey: string, newSessionId: string, stream: StreamHandle) => {
            if (oldKey === newSessionId) {
                return
            }
            const oldEntry = entriesRef.current[oldKey] ?? EMPTY_ENTRY
            const nextEntries = { ...entriesRef.current }
            delete nextEntries[oldKey]
            nextEntries[newSessionId] = {
                messages: oldEntry.messages,
                permissions: oldEntry.permissions,
                permissionMode: oldEntry.permissionMode,
                isStreaming: true,
            }
            entriesRef.current = nextEntries
            setEntries(nextEntries)
            streamsRef.current.delete(oldKey)
            streamsRef.current.set(newSessionId, stream)
            if (activeKeyRef.current === oldKey) {
                activateKey(newSessionId)
            }
        },
        [activateKey],
    )

    const stop = useCallback(() => {
        const key = activeKeyRef.current
        const stream = streamsRef.current.get(key)
        if (!stream) {
            return
        }
        stream.stopped = true
        if (!isDraftKey(key)) {
            void abortAiChat(key).catch(() => undefined)
        }
        stream.controller.abort()
        mutateEntry(key, (entry) => ({ ...entry, permissions: EMPTY_PERMISSIONS }))
    }, [mutateEntry])

    const sendMessage = useCallback(
        async (text: string, attachments: AiUploadAttachment[] = [], model?: AiModelRef | null) => {
            const trimmed = text.trim()
            if (!trimmed && attachments.length === 0) {
                return
            }
            const initialKey = activeKeyRef.current
            if (entriesRef.current[initialKey]?.isStreaming) {
                return
            }
            const permissionMode = entriesRef.current[initialKey]?.permissionMode ?? 'ask'
            const optimisticAttachments = attachments.length
                ? attachments.map((attachment) => ({
                    name: attachment.name,
                    mime: attachment.mime,
                    previewUrl: attachment.mime.startsWith('image/') ? attachment.uri : undefined,
                }))
                : undefined
            const controller = new AbortController()
            const stream: StreamHandle = { controller, stopped: false }
            streamsRef.current.set(initialKey, stream)
            let streamKey = initialKey
            setErrorCode(null)
            mutateEntry(initialKey, (entry) => ({
                ...entry,
                isStreaming: true,
                messages: [
                    ...entry.messages,
                    {
                        role: 'user',
                        text: trimmed,
                        ...(optimisticAttachments ? { attachments: optimisticAttachments } : {}),
                    },
                    { role: 'assistant', text: '', streaming: true },
                ],
            }))

            const isCurrent = () => streamsRef.current.get(streamKey) === stream
            const handleSessionEvent = (sessionId: string) => {
                if (streamKey === sessionId) {
                    return
                }
                const oldKey = streamKey
                migrateStreamToSession(oldKey, sessionId, stream)
                streamKey = sessionId
                void loadSessions()
            }

            try {
                const headerSessionId = await streamAiChat(
                    {
                        session_id: isDraftKey(streamKey) ? undefined : streamKey,
                        agent_id: agentId,
                        permission_mode: permissionMode,
                        message: trimmed,
                        locale: resolveAppCatalogLocale(i18n.resolvedLanguage ?? i18n.language),
                        provider_id: model?.provider_id,
                        model_id: model?.id,
                        variant: model?.variant,
                        page_context: pageContext ? { ...pageContext } : undefined,
                        files: attachments.length
                            ? attachments.map((attachment) => ({ uri: attachment.uri, name: attachment.name }))
                            : undefined,
                    },
                    (event, data) => {
                        if (!isCurrent()) {
                            return
                        }
                        if (event === 'session' && typeof data.session_id === 'string') {
                            handleSessionEvent(data.session_id)
                            return
                        }
                        if (event === 'delta' && typeof data.text === 'string') {
                            mutateEntry(streamKey, (entry) => ({
                                ...entry,
                                messages: appendAssistantText(entry.messages, data.text as string),
                            }))
                            return
                        }
                        if (event === 'permission.required') {
                            const permission = data.permission as AiPermissionRequest | undefined
                            if (permission && typeof permission.id === 'string') {
                                mutateEntry(streamKey, (entry) => ({
                                    ...entry,
                                    permissions: upsertPermission(entry.permissions, permission),
                                }))
                            }
                            return
                        }
                        if (event === 'permission.resolved') {
                            const requestId = typeof data.request_id === 'string' ? data.request_id : ''
                            if (requestId) {
                                mutateEntry(streamKey, (entry) => ({
                                    ...entry,
                                    permissions: removePermission(entry.permissions, requestId),
                                }))
                            }
                            return
                        }
                        if (event === 'error') {
                            const code = typeof data.code === 'string' ? data.code : 'AI_ERROR'
                            mutateEntry(streamKey, (entry) => ({
                                ...entry,
                                messages: markAssistantError(entry.messages, code),
                            }))
                        }
                    },
                    controller.signal,
                )
                if (!isCurrent()) {
                    return
                }
                if (isDraftKey(streamKey) && headerSessionId) {
                    handleSessionEvent(headerSessionId)
                }
                if (!isDraftKey(streamKey) && !stream.stopped) {
                    try {
                        const [history, permissionState] = await Promise.all([
                            fetchAiMessages(streamKey),
                            fetchAiSessionPermissions(streamKey).catch(() => null),
                        ])
                        if (isCurrent() && history.some((message) => message.role === 'assistant')) {
                            mutateEntry(streamKey, (entry) => ({
                                ...entry,
                                messages: mergeAttachmentPreviews(history, entry.messages),
                                ...(permissionState
                                    ? {
                                        permissions: permissionState.permissions,
                                        permissionMode: permissionState.permission_mode,
                                    }
                                    : {}),
                            }))
                        }
                    } catch {
                        // Keep the streamed answer if the history refresh fails.
                    }
                }
            } catch (error) {
                if (!isCurrent()) {
                    return
                }
                const code =
                    controller.signal.aborted || stream.stopped
                        ? 'AI_ABORTED'
                        : error instanceof AiApiError
                            ? error.code ?? 'AI_ERROR'
                            : 'AI_ERROR'
                mutateEntry(streamKey, (entry) => ({
                    ...entry,
                    messages: markAssistantError(entry.messages, code),
                }))
            } finally {
                if (isCurrent()) {
                    streamsRef.current.delete(streamKey)
                    setEntryStreaming(streamKey, false)
                }
            }
        },
        [
            agentId,
            i18n.language,
            i18n.resolvedLanguage,
            loadSessions,
            migrateStreamToSession,
            mutateEntry,
            pageContext,
            setEntryStreaming,
        ],
    )

    const regenerate = useCallback(async (model?: AiModelRef | null) => {
        const targetKey = activeKeyRef.current
        if (isDraftKey(targetKey) || entriesRef.current[targetKey]?.isStreaming) {
            return
        }
        const controller = new AbortController()
        const stream: StreamHandle = { controller, stopped: false }
        streamsRef.current.set(targetKey, stream)
        setErrorCode(null)
        mutateEntry(targetKey, (entry) => ({
            ...entry,
            isStreaming: true,
            messages: replaceAssistantForRegenerate(entry.messages),
        }))
        const isCurrent = () => streamsRef.current.get(targetKey) === stream
        try {
            await regenerateAiChat(
                targetKey,
                {
                    locale: resolveAppCatalogLocale(i18n.resolvedLanguage ?? i18n.language),
                    provider_id: model?.provider_id,
                    model_id: model?.id,
                    variant: model?.variant,
                    page_context: pageContext ? { ...pageContext } : undefined,
                },
                (event, data) => {
                    if (!isCurrent()) {
                        return
                    }
                    if (event === 'delta' && typeof data.text === 'string') {
                        mutateEntry(targetKey, (entry) => ({
                            ...entry,
                            messages: appendAssistantText(entry.messages, data.text as string),
                        }))
                        return
                    }
                    if (event === 'permission.required') {
                        const permission = data.permission as AiPermissionRequest | undefined
                        if (permission && typeof permission.id === 'string') {
                            mutateEntry(targetKey, (entry) => ({
                                ...entry,
                                permissions: upsertPermission(entry.permissions, permission),
                            }))
                        }
                        return
                    }
                    if (event === 'permission.resolved') {
                        const requestId = typeof data.request_id === 'string' ? data.request_id : ''
                        if (requestId) {
                            mutateEntry(targetKey, (entry) => ({
                                ...entry,
                                permissions: removePermission(entry.permissions, requestId),
                            }))
                        }
                        return
                    }
                    if (event === 'error') {
                        const code = typeof data.code === 'string' ? data.code : 'AI_ERROR'
                        mutateEntry(targetKey, (entry) => ({
                            ...entry,
                            messages: markAssistantError(entry.messages, code),
                        }))
                    }
                },
                controller.signal,
            )
            if (!isCurrent()) {
                return
            }
            if (!stream.stopped) {
                try {
                    const [history, permissionState] = await Promise.all([
                        fetchAiMessages(targetKey),
                        fetchAiSessionPermissions(targetKey).catch(() => null),
                    ])
                    if (isCurrent() && history.some((message) => message.role === 'assistant')) {
                        mutateEntry(targetKey, (entry) => ({
                            ...entry,
                            messages: mergeAttachmentPreviews(history, entry.messages),
                            ...(permissionState
                                ? {
                                    permissions: permissionState.permissions,
                                    permissionMode: permissionState.permission_mode,
                                }
                                : {}),
                        }))
                    }
                } catch {
                    // Keep the streamed answer if the history refresh fails.
                }
            }
        } catch (error) {
            if (!isCurrent()) {
                return
            }
            const code =
                controller.signal.aborted || stream.stopped
                    ? 'AI_ABORTED'
                    : error instanceof AiApiError
                        ? error.code ?? 'AI_ERROR'
                        : 'AI_ERROR'
            mutateEntry(targetKey, (entry) => ({
                ...entry,
                messages: markAssistantError(entry.messages, code),
            }))
        } finally {
            if (isCurrent()) {
                streamsRef.current.delete(targetKey)
                setEntryStreaming(targetKey, false)
            }
        }
    }, [i18n.language, i18n.resolvedLanguage, mutateEntry, pageContext, setEntryStreaming])

    const newChat = useCallback(() => {
        loadRequestRef.current += 1
        activateKey(makeDraftKey())
        setErrorCode(null)
        setLoadingSession(false)
    }, [activateKey, makeDraftKey])

    const loadSession = useCallback(
        async (targetSessionId: string) => {
            loadRequestRef.current += 1
            const requestId = loadRequestRef.current
            activateKey(targetSessionId)
            setErrorCode(null)
            setLoadingSession(false)
            if (streamsRef.current.has(targetSessionId)) {
                return
            }
            if ((entriesRef.current[targetSessionId]?.messages.length ?? 0) > 0) {
                return
            }
            setLoadingSession(true)
            try {
                const [history, permissionState] = await Promise.all([
                    fetchAiMessages(targetSessionId),
                    fetchAiSessionPermissions(targetSessionId).catch(() => null),
                ])
                mutateEntry(targetSessionId, () => ({
                    messages: history,
                    permissions: permissionState?.permissions ?? EMPTY_PERMISSIONS,
                    permissionMode: permissionState?.permission_mode ?? 'ask',
                    isStreaming: streamsRef.current.has(targetSessionId),
                }))
            } catch (error) {
                if (loadRequestRef.current === requestId) {
                    setErrorCode(error instanceof AiApiError ? error.code ?? 'AI_ERROR' : 'AI_ERROR')
                }
            } finally {
                if (loadRequestRef.current === requestId) {
                    setLoadingSession(false)
                }
            }
        },
        [activateKey, mutateEntry],
    )

    useEffect(() => {
        if (!initialSession) {
            return
        }
        const requestId = ++loadRequestRef.current
        activateKey(initialSession)
        setLoadingSession(true)
        Promise.all([
            fetchAiMessages(initialSession),
            fetchAiSessionPermissions(initialSession).catch(() => null),
        ])
            .then(([history, permissionState]) => {
                mutateEntry(initialSession, () => ({
                    messages: history,
                    permissions: permissionState?.permissions ?? EMPTY_PERMISSIONS,
                    permissionMode: permissionState?.permission_mode ?? 'ask',
                    isStreaming: streamsRef.current.has(initialSession),
                }))
            })
            .catch(() => {
                if (activeKeyRef.current === initialSession) {
                    activateKey(makeDraftKey())
                }
            })
            .finally(() => {
                if (loadRequestRef.current === requestId) {
                    setLoadingSession(false)
                }
            })
    }, [activateKey, initialSession, makeDraftKey, mutateEntry])

    useEffect(
        () => () => {
            streamsRef.current.forEach((stream, key) => {
                stream.stopped = true
                stream.controller.abort()
                if (!isDraftKey(key)) {
                    void abortAiChat(key).catch(() => undefined)
                }
            })
            streamsRef.current.clear()
        },
        [],
    )

    const updateSession = useCallback(
        async (targetSessionId: string, updates: { title?: string; pinned?: boolean }) => {
            const updated = await updateAiSession(targetSessionId, updates)
            setSessions((previous) =>
                previous
                    .map((item) => (item.id === targetSessionId ? { ...item, ...updated } : item))
                    .sort((a, b) => {
                        if (Boolean(a.pinned) !== Boolean(b.pinned)) {
                            return a.pinned ? -1 : 1
                        }
                        return (b.updated_at || '').localeCompare(a.updated_at || '')
                    }),
            )
            return updated
        },
        [],
    )

    const clearDeletedSessions = useCallback(
        (deleted: Set<string>) => {
            const nextEntries = { ...entriesRef.current }
            let entriesChanged = false
            deleted.forEach((id) => {
                const stream = streamsRef.current.get(id)
                if (stream) {
                    stream.stopped = true
                    stream.controller.abort()
                    if (!isDraftKey(id)) {
                        void abortAiChat(id).catch(() => undefined)
                    }
                    streamsRef.current.delete(id)
                }
                if (id in nextEntries) {
                    delete nextEntries[id]
                    entriesChanged = true
                }
            })
            if (entriesChanged) {
                entriesRef.current = nextEntries
                setEntries(nextEntries)
            }
            setSessions((previous) => previous.filter((item) => !deleted.has(item.id)))
            if (deleted.has(activeKeyRef.current)) {
                loadRequestRef.current += 1
                activateKey(makeDraftKey())
                setErrorCode(null)
                setLoadingSession(false)
            }
        },
        [activateKey, makeDraftKey],
    )

    const deleteSession = useCallback(
        async (targetSessionId: string) => {
            await deleteAiSession(targetSessionId)
            clearDeletedSessions(new Set([targetSessionId]))
        },
        [clearDeletedSessions],
    )

    const deleteSessions = useCallback(
        async (targetSessionIds: string[]) => {
            if (targetSessionIds.length === 0) {
                return
            }
            const results = await Promise.allSettled(targetSessionIds.map((target) => deleteAiSession(target)))
            const deleted = new Set(
                targetSessionIds.filter((_, index) => results[index]?.status === 'fulfilled'),
            )
            if (deleted.size > 0) {
                clearDeletedSessions(deleted)
            }
            const failed = results.find((result): result is PromiseRejectedResult => result.status === 'rejected')
            if (failed) {
                throw failed.reason
            }
        },
        [clearDeletedSessions],
    )

    const changePermissionMode = useCallback(
        async (mode: AiPermissionMode) => {
            const key = activeKeyRef.current
            if (isDraftKey(key)) {
                mutateEntry(key, (entry) => ({ ...entry, permissionMode: mode }))
                return mode
            }
            const updated = await updateAiSession(key, { permission_mode: mode })
            mutateEntry(key, (entry) => ({
                ...entry,
                permissionMode: updated.permission_mode ?? mode,
            }))
            return updated.permission_mode ?? mode
        },
        [mutateEntry],
    )

    const replyPermission = useCallback(
        async (requestId: string, decision: AiPermissionDecision) => {
            const key = activeKeyRef.current
            if (isDraftKey(key)) {
                return
            }
            await replyAiPermission(key, requestId, decision)
            mutateEntry(key, (entry) => ({
                ...entry,
                permissions: removePermission(entry.permissions, requestId),
            }))
        },
        [mutateEntry],
    )

    const activeEntry = entries[activeKey] ?? EMPTY_ENTRY
    const sessionId = isDraftKey(activeKey) ? null : activeKey

    return {
        messages: activeEntry.messages,
        permissions: activeEntry.permissions,
        permissionMode: activeEntry.permissionMode,
        sessionId,
        isStreaming: activeEntry.isStreaming,
        loadingSession,
        errorCode,
        sessions,
        sessionsLoading,
        sendMessage,
        stop,
        newChat,
        loadSession,
        loadSessions,
        updateSession,
        deleteSession,
        deleteSessions,
        regenerate,
        changePermissionMode,
        replyPermission,
    }
}
